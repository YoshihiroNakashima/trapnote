"""サーバー側（aiohttp）。Session がプロジェクトと裏の処理を持ち、API がそれを画面に出す"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
import shutil
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from aiohttp import web

from . import APP_ID, APP_NAME, BUILD, BUILD_TIME, VERSION, camtrapdp, cross, detect, dialogs, export as export_mod, judge, media, merge as merge_mod, repro, scan as scan_mod, spot, station, stay as stay_mod, taxa as taxa_mod, timelapse, train, yolo
from .config import APP_DIR, DATA_DIR, STATIC_DIR, Settings, State, edition
from . import lang
from .lang import T
from .jobs import ArchiveJob, CatalogBuildJob, CatalogImportJob, CrossCopyJob, CrossImportJob, CrossRemoveJob, CrossSyncJob, DetectJob, FilesOutJob, LabelsJob, Lane, MetaJob, ReclassifyJob, ScanJob, SpeciesModelJob, SubsetExportJob, TrainJob, TranscodeJob, YoloExportJob, YoloImportJob
from .paths import is_foreground_path, key, norm, note_foreground_read
from .pattern import names_in, preview as pattern_preview
from .project import PROJECT_DIRNAME, Project, find_project_for_root, is_project_dir

log = logging.getLogger(__name__)


class ApiError(Exception):
    def __init__(self, msg: str, status: int = 400):
        super().__init__(msg)
        self.status = status


class Session:
    def __init__(self):
        self.settings = Settings()
        self.state = State()
        self.project: Project | None = None
        self.io = ThreadPoolExecutor(max_workers=8, thread_name_prefix="io")
        self.bg = Lane("bg", self)
        self.tc = Lane("transcode", self)
        self.ar = Lane("archive", self)
        self.ml = Lane("ml", self)
        self.cr = Lane("cross", self)                 # 横断プロジェクトの長い処理（種名 CSV の読み込み・カタログの作成）。自分でプロジェクトを開くので、閉じても別のプロジェクトを開いても続く
        self._hub = None
        self._tc_lock = threading.Lock()
        self._transcoding: dict[int, threading.Event] = {}
        self._thumb_sem = threading.Semaphore(4)
        self.undo_stack: list[int] = []
        self.opening = False

    # ---------- ジョブから使う ----------
    def db(self):
        return self.project.db if self.project else None

    def after_scan(self, res: dict) -> None:
        if self.project is None or self.project.is_cross:   # 横断プロジェクトは取り込んだ全動画のメタデータを前もって取らない（NAS で数十万本だと何時間もかかる）。開いたとき・検出するときに 1 本ずつ取る
            return
        if res.get("added") or res.get("changed") or self.project.db.scalar("SELECT COUNT(*) FROM items WHERE meta_state=0 AND missing=0"):
            self.bg.submit(MetaJob())

    # ---------- プロジェクト ----------
    def open_project(self, path: str, create: bool = False, kind: str | None = None) -> dict:
        path = norm(path)
        if os.path.isfile(path) and os.path.basename(path).lower() == "project.json":
            path = os.path.dirname(path)
        if create and kind == "cross" and os.path.dirname(path.rstrip("/")) in ("", path.rstrip("/")):   # ドライブの直下（H:/）だと TrapNote フォルダ = アプリのフォルダになりかねない
            raise ApiError(T(f"ドライブの直下には横断プロジェクトを作れません。置き場のフォルダを指定してください（例: {path.rstrip('/')}/Studies/gold。なければ作ります）", f"A cross project cannot be created directly under a drive. Give a folder for it (for example {path.rstrip('/')}/Studies/gold; it is created if it does not exist)"))
        if not os.path.isdir(path):
            if kind == "cross" and create:                # 横断プロジェクトの置き場は作ってよい（動画のフォルダではない）
                os.makedirs(path, exist_ok=True)
            else:
                raise ApiError(T(f"フォルダがありません: {path}", f"The folder does not exist: {path}"))
        if is_project_dir(path):
            pdir, root = path, None
        else:
            found = find_project_for_root(path)
            if found:
                pdir, root = found, path
            elif create and kind == "cross":               # 横断: 置き場のフォルダ自体がプロジェクト（H:/Studies/gold）。同じ親の下に名前を変えて何個でも置け、調査回の TrapNote フォルダと紛れない
                pdir, root = path, path
            elif create:
                pdir, root = norm(os.path.join(path, PROJECT_DIRNAME)), path
            else:
                return dict(needs_create=True, path=path)
        if create and not is_project_dir(pdir) and key(pdir) == key(str(APP_DIR)):
            raise ApiError(T("アプリのフォルダ（TrapNote）にはプロジェクトを作れません。別のフォルダを指定してください", "A project cannot be created in the application folder (TrapNote). Choose another folder"))
        fresh = bool(create) and not is_project_dir(pdir)
        self.close_project()
        try:
            # 画面が英語のときに新しく作るプロジェクト（横断を除く）は、種リストを空から始める（確認事項 149 回目。使う人が、自分の調査地の種を登録する）
            empty = fresh and kind != "cross" and str(self.settings.get("language") or "ja") == "en"
            self.project = Project(pdir, root=root, create=create, kind=kind, species_init="empty" if empty else "default")
        except FileNotFoundError as e:
            raise ApiError(str(e))
        if fresh and not self.project.is_cross:        # フォルダを開いて作ったばかりのプロジェクト: 走査のあとで、地点のフォルダを一度だけ訊く（公開版と Lite。station.py）
            self.project.data["station_asked"] = False
            self.project.save()
        if not self.project.root:
            return dict(needs_root=True, project=self.project.to_dict())
        self.settings.remember_project(self.project.dir)
        self.state.last_project = self.project.dir
        self.state.save()
        if not self.project.is_cross:                  # 横断プロジェクトは開いたときの「動画の確認」（参照先の動画の stat）を自動でしない。数十万件だと長く、ほかの処理を止めるため。「更新」で手動
            self.bg.submit(ScanJob())
        return dict(project=self.project.to_dict())

    def set_root(self, root: str) -> dict:
        if not self.project:
            raise ApiError(T("プロジェクトが開いていません", "No project is open"))
        root = norm(root)
        if not os.path.isdir(root):
            raise ApiError(T(f"フォルダがありません: {root}", f"The folder does not exist: {root}"))
        self.project.set_root(root)
        self.settings.remember_project(self.project.dir)
        self.state.last_project = self.project.dir
        self.state.save()
        if not self.project.is_cross:                  # 横断プロジェクトは開いたときの「動画の確認」（参照先の動画の stat）を自動でしない。数十万件だと長く、ほかの処理を止めるため。「更新」で手動
            self.bg.submit(ScanJob())
        return dict(project=self.project.to_dict())

    def close_project(self) -> None:
        if self.project:
            self.bg.stop_all()
            self.tc.stop_all()
            self.ar.stop_all()
            self.project.close()
            self.project = None

    def need(self) -> Project:
        if not self.project or not self.project.root:
            raise ApiError(T("プロジェクトが開いていません", "No project is open"))
        return self.project

    # ---------- 再生用の動画 ----------
    def item_path(self, item_id: int) -> tuple[dict, str]:
        p = self.need()
        r = p.db.q1("SELECT id, rel_path, kind, vcodec, acodec, container, meta_state FROM items WHERE id=?", (item_id,))
        if r is None:
            raise ApiError(T("対象がありません", "The item does not exist"), 404)
        return dict(r), p.abs_path(r["rel_path"])

    def ensure_playable(self, item_id: int, wait: bool, no_mjpeg: bool = False) -> dict:
        """再生できる状態にする。direct: 元のファイルをそのまま再生。mjpeg: MJPEG の AVI を画面側がそのまま読む（変換なし）。
        それ以外は変換した MP4（cache）。wait=False なら変換を始めて戻る"""
        it, src = self.item_path(item_id)
        if it["kind"] != "video":
            return dict(ready=True, direct=True, made=False)
        if not os.path.isfile(src):
            raise ApiError(T("ファイルがありません", "The file does not exist"), 404)
        if it["meta_state"] != 1:                     # メタデータがまだなら、ここで取って覚える（横断プロジェクトの取り込んだ動画など）
            ffmpeg, ffprobe = media.find_ffmpeg(self.settings.get("ffmpeg_path", ""))
            m = media.probe(src, ffmpeg, ffprobe, bool(self.project.setting("z_is_utc")))
            it.update(vcodec=m["vcodec"], acodec=m["acodec"], container=m["container"])
            try:
                from .jobs import apply_meta
                with self.project.db.tx() as c:
                    apply_meta(c, item_id, m, None)
            except Exception as e:
                log.debug(T("メタデータの保存に失敗: %s", "Could not save the metadata: %s"), e)
        codec = self.settings.get("transcode_codec", "h264")
        if codec == "h264" and media.direct_playable(it["vcodec"], it["acodec"], it["container"]):
            return dict(ready=True, direct=True, made=False)
        if (not no_mjpeg and self.settings.get("avi_direct", True) and (it["vcodec"] or "").lower() == "mjpeg"
                and (it["container"] or "").lower() in ("avi", "mjpeg")):
            return dict(ready=True, direct=False, mjpeg=True, made=False)
        dst = media.video_cache_path(self.project.cache_dir("video"), it["rel_path"], codec)
        if os.path.isfile(dst):
            media.touch(dst)
            return dict(ready=True, direct=False, made=False)
        with self._tc_lock:
            ev = self._transcoding.get(item_id)
            if ev is None:
                ev = threading.Event()
                self._transcoding[item_id] = ev
                mine = True
            else:
                mine = False
        if not mine:
            if wait:
                ev.wait()
                return dict(ready=os.path.isfile(dst), direct=False, made=False)
            return dict(ready=False, direct=False, transcoding=True)
        if not wait:
            self.io.submit(self._transcode_one, item_id, src, dst, ev, it["vcodec"])
            return dict(ready=False, direct=False, transcoding=True)
        self._transcode_one(item_id, src, dst, ev, it["vcodec"])
        if not os.path.isfile(dst):
            raise ApiError(T("変換に失敗しました", "The conversion failed"))
        return dict(ready=True, direct=False, made=True)

    def _transcode_one(self, item_id: int, src: str, dst: str, ev: threading.Event, vcodec: str | None = None) -> None:
        try:
            ffmpeg, _ = media.find_ffmpeg(self.settings.get("ffmpeg_path", ""))
            if not ffmpeg:
                raise RuntimeError(T("ffmpeg がありません（設定で場所を指定してください）", "ffmpeg was not found (set its location in Settings)"))
            t0 = time.time()
            how = media.transcode(ffmpeg, src, dst, int(self.settings.get("transcode_max_width", 1280)), self.settings.get("transcode_codec", "h264"),
                                  vcodec, media.has_nvenc(ffmpeg))
            log.info(T("変換 %.1f 秒（%s）: %s", "Converted in %.1f s (%s): %s"), time.time() - t0, how, src)
            media.trim_cache(self.project.cache_dir("video"), int(float(self.settings.get("cache_limit_gb", 20)) * (1 << 30)), keep={dst})
        except Exception as e:
            log.warning(T("変換の失敗 %s: %s", "Conversion failed %s: %s"), src, e)
            self._last_tc_error = f"{e}"
        finally:
            with self._tc_lock:
                self._transcoding.pop(item_id, None)
            ev.set()

    def transcoding_ids(self) -> set[int]:
        with self._tc_lock:
            return set(self._transcoding.keys())

    def mjpeg_ids(self, ids: list[int]) -> list[int]:
        """このうち MJPEG の AVI で画面側がそのまま読むもの（メタデータ取得済みのものだけ分かる）"""
        p = self.need()
        if not self.settings.get("avi_direct", True):
            return []
        out = []
        for iid in ids:
            r = p.db.q1("SELECT kind, vcodec, container, meta_state FROM items WHERE id=?", (iid,))
            if r and r["kind"] == "video" and r["meta_state"] == 1 and (r["vcodec"] or "").lower() == "mjpeg" and (r["container"] or "").lower() in ("avi", "mjpeg"):
                out.append(iid)
        return out

    def prefetch(self, ids: list[int]) -> None:
        if not ids:
            return
        p = self.need()
        todo = []
        for iid in ids:
            r = p.db.q1("SELECT kind, rel_path, vcodec, acodec, container, meta_state FROM items WHERE id=?", (iid,))
            if r is None or r["kind"] != "video":
                continue
            codec = self.settings.get("transcode_codec", "h264")
            if codec == "h264" and r["meta_state"] == 1 and media.direct_playable(r["vcodec"], r["acodec"], r["container"]):
                continue
            if (self.settings.get("avi_direct", True) and (r["vcodec"] or "").lower() == "mjpeg" and (r["container"] or "").lower() in ("avi", "mjpeg")):
                continue              # MJPEG の AVI は画面側がそのまま読む（変換しない。変換すると HDD / NAS の読み出しを取り合って、いま見ている動画の読み込みが遅くなる）
            if os.path.isfile(media.video_cache_path(p.cache_dir("video"), r["rel_path"], codec)):
                continue
            todo.append(iid)
        if todo:
            self.tc.stop_all()        # 先に積んだ分は捨てて、いま見ているものの続きを優先する
            self.tc.submit(TranscodeJob(todo, T("次の動画の変換", "Converting the next videos")))

    # ---------- 保存用の変換 ----------
    def archive_targets(self, item_ids: list[int] | None, f: dict | None = None) -> list[dict]:
        """変換の対象: ブラウザで直接再生できない動画（AVI など。メタデータ取得済み）で、まだ変換していないもの"""
        p = self.need()
        if item_ids:
            qs = ",".join("?" * len(item_ids))
            rows = p.db.q(f"SELECT id, rel_path, kind, vcodec, acodec, container, meta_state, duration, datetime, size FROM items WHERE id IN ({qs}) AND missing=0 ORDER BY id", tuple(item_ids))
        else:
            where, params = judge.build_where(f or {})
            rows = p.db.q(f"SELECT id, rel_path, kind, vcodec, acodec, container, meta_state, duration, datetime, size FROM items WHERE {where} AND kind='video' AND meta_state=1 ORDER BY station, datetime, id", params)
        return [dict(r) for r in rows if r["kind"] == "video" and r["meta_state"] == 1 and not media.direct_playable(r["vcodec"], r["acodec"], r["container"])]

    def archive_plan(self, f: dict) -> dict:
        p = self.need()
        rows = self.archive_targets(None, f)
        ffmpeg, _ = media.find_ffmpeg(self.settings.get("ffmpeg_path", ""))
        done = p.db.q1("SELECT COUNT(*) AS n, COALESCE(SUM(orig_size), 0) AS o, COALESCE(SUM(size), 0) AS s FROM items WHERE orig_rel_path IS NOT NULL")
        pending_meta = int(p.db.scalar("SELECT COUNT(*) FROM items WHERE kind='video' AND meta_state=0 AND missing=0") or 0)
        return dict(n=len(rows), bytes=sum(int(r["size"] or 0) for r in rows), nvenc=media.has_nvenc(ffmpeg), ffmpeg=ffmpeg,
                    done=dict(n=done["n"], orig_bytes=done["o"], new_bytes=done["s"]), pending_meta=pending_meta,
                    containers=sorted({(r["container"] or "") + "/" + (r["vcodec"] or "?") for r in rows}))

    def thumb(self, item_id: int) -> str:
        it, src = self.item_path(item_id)
        dst = media.thumb_cache_path(self.project.cache_dir("thumb"), it["rel_path"])
        if os.path.isfile(dst):
            return dst
        if not os.path.isfile(src):
            raise ApiError(T("ファイルがありません", "The file does not exist"), 404)
        with self._thumb_sem:
            if not os.path.isfile(dst):
                ffmpeg, _ = media.find_ffmpeg(self.settings.get("ffmpeg_path", ""))
                media.make_thumb(ffmpeg, src, dst)
        return dst

    # ---------- 検出と種判別（第 2 段階） ----------
    def models_dir(self) -> str:
        d = self.settings.get("models_dir") or str(DATA_DIR / "models")
        os.makedirs(d, exist_ok=True)
        train.SHARED_DIR = os.path.join(d, "local")      # 追加学習のモデルの共有の置き場
        return d

    def taxa(self):
        """SpeciesNet が知っている種の一覧と geofence（モデルのファイルから読む。まだ取ってきていなければ None）"""
        return taxa_mod.load(self.models_dir(), str((self.project.setting("speciesnet_model") if self.project else "") or ""))

    def model_hub(self):
        if self._hub is None:
            self._hub = detect.ModelHub(self.settings, self.models_dir())
        return self._hub

    def detect_plan(self, f: dict) -> dict:
        """検出の対象の数と環境"""
        p = self.need()
        where, params = judge.build_where(f or {})
        base = f"FROM items WHERE {where} AND missing=0 AND meta_state<>2"
        n_all = int(p.db.scalar(f"SELECT COUNT(*) {base}", params) or 0)
        n_todo = int(p.db.scalar(f"SELECT COUNT(*) {base} AND det_state=0", params) or 0)
        n_todo_nv = int(p.db.scalar(f"SELECT COUNT(*) {base} AND det_state=0 AND status<>'verified'", params) or 0)
        n_done = int(p.db.scalar(f"SELECT COUNT(*) {base} AND det_state=1", params) or 0)
        n_fail = int(p.db.scalar(f"SELECT COUNT(*) {base} AND det_state=2", params) or 0)
        n_low = int(p.db.scalar(f"SELECT COUNT(*) {base} AND flag='low'", params) or 0)
        pending_meta = int(p.db.scalar("SELECT COUNT(*) FROM items WHERE meta_state=0 AND missing=0") or 0)
        env = detect.env_status(self.settings, self.models_dir())
        if env["ok"] and self._hub is None and env["torch"] and not env["fake"]:
            pass        # torch はまだ読まない（読み込みは最初のジョブで）
        return dict(n_all=n_all, n_todo=n_todo, n_todo_unverified=n_todo_nv, n_done=n_done, n_failed=n_fail, n_low=n_low, pending_meta=pending_meta,
                    env=env, local_models=[dict(name=m["name"], kind=m.get("kind")) for m in train.list_models(p)], settings={k: p.setting(k) for k in ("md_model", "classifier", "speciesnet_model", "frame_first_sec", "frame_first_fps", "frame_interval_sec",
                                                                   "animal_threshold", "animal_min_frames", "person_threshold", "person_min_frames",
                                                                   "species_p1", "species_p2", "species_k", "species_empty_p", "species_pick", "max_crops", "detect_image_size", "save_features", "detect_skip_verified", "country")},
                    device=self.settings.get("device", "auto"), batch_size=self.settings.get("batch_size", 8))

    def train_plan(self) -> dict:
        """追加学習の材料の数（確認済み・特徴量あり・学習から外す・地点ごと・種ごと）と、学習済みのモデル"""
        p = self.need()
        d = train.plan_counts(p)
        env = detect.env_status(self.settings, self.models_dir())
        # 材料に加えられる候補 = 最近開いたプロジェクト（いまのを除く）
        recent = [dict(path=x, name=os.path.basename(os.path.dirname(x)) or x) for x in self.settings.get("recent_projects", []) if key(x) != key(p.dir)]
        d.update(models=train.list_models(p), classifier=p.setting("classifier"), env=env, recent=recent,
                 settings={k: p.setting(k) for k in train.TRAIN_DEFAULTS}, device=self.settings.get("device", "auto"))
        return d

    def detections_of(self, item_id: int) -> dict:
        p = self.need()
        it = p.db.q1("SELECT det_state, det_json, cls_state, cls_json, flag FROM items WHERE id=?", (item_id,))
        if it is None:
            raise ApiError(T("対象がありません", "The item does not exist"), 404)
        rows = p.db.q("SELECT t_sec, category, conf, x, y, w, h, species, sp_conf FROM detections WHERE item_id=? ORDER BY t_sec, conf DESC", (item_id,))
        return dict(det_state=it["det_state"], det=json.loads(it["det_json"]) if it["det_json"] else None, cls_state=it["cls_state"],
                    cls=json.loads(it["cls_json"]) if it["cls_json"] else None, flag=it["flag"],
                    boxes=[dict(t=r["t_sec"], c=r["category"], p=r["conf"], x=r["x"], y=r["y"], w=r["w"], h=r["h"], sp=r["species"], sp_p=r["sp_conf"]) for r in rows])

    # ---------- 画面に渡す状態 ----------
    def snapshot(self) -> dict:
        ffmpeg, ffprobe = media.find_ffmpeg(self.settings.get("ffmpeg_path", ""))
        d = dict(app=APP_ID, app_name=APP_NAME, version=VERSION, build=BUILD, build_time=BUILD_TIME, edition=edition(),
                 settings=self.settings.to_dict(), project=self.project.to_dict() if self.project else None,
                 ffmpeg=dict(ffmpeg=ffmpeg, ffprobe=ffprobe), jobs=self.jobs_status(), ui=self.state.ui,
                 recent_projects=self.settings.get("recent_projects", []), platform=os.name,
                 station_ask=bool(self.project and self.project.data.get("station_asked") is False))      # まだ地点のフォルダを訊いていない（作ったばかりのプロジェクト）
        if self.project and self.project.root:
            d["facets"] = judge.facets(self.project.db)
            d["species"] = self.project.species.to_dict()
            d["fields"] = self.project.fields.to_dict()
            d["conflicts_n"] = len(json.loads(self.project.db.get_meta("conflicts") or "{}"))
            d["last_item"] = self.state.last_item.get(self.project.dir)
            d["export_tag"] = export_mod.season_tag(self.project)      # 書き出すファイルの名前の前に付ける「<調査回>_」
        return d

    def jobs_status(self) -> dict:
        return dict(bg=self.bg.status(), transcode=self.tc.status(), archive=self.ar.status(), ml=self.ml.status(), cross=self.cr.status(), transcoding=sorted(self.transcoding_ids()), build=BUILD)

    def busy_lanes(self) -> list[str]:
        """処理が走っている（か、待っている）レーンの名前。起動のとき（app.py）に、動いているサーバーを止めてよいかを決めるのに使う。
        再生用の変換（transcode）は数えない（開いた動画のためのもので、止めても作り直せる）"""
        out = []
        for name, lane in (("bg", self.bg), ("archive", self.ar), ("ml", self.ml), ("cross", self.cr)):
            st = lane.status() or {}
            if st.get("current") or st.get("queued"):
                out.append(name)
        return out

    def close(self) -> None:
        self.cr.stop_all()
        self.close_project()
        self.bg.close()
        self.tc.close()
        self.ar.close()
        self.ml.close()
        self.cr.close()
        self.io.shutdown(wait=False)


# ---------- HTTP ----------
def jr(data, status: int = 200) -> web.Response:
    return web.json_response(data, status=status, dumps=lambda d: json.dumps(d, ensure_ascii=False))


@web.middleware
async def errors_mw(request, handler):
    try:
        if is_foreground_path(request.method, request.path):       # 画面が人のために読むもの（再生・サムネイルなど）: 裏の処理は、これが続く間だけ読み出しの優先度を下げる（paths.foreground_active）
            note_foreground_read()
        resp = await handler(request)
        if request.path.startswith("/static/"):
            resp.headers["Cache-Control"] = "no-cache"
        return resp
    except ApiError as e:
        return jr(dict(error=str(e)), e.status)
    except web.HTTPException:
        raise
    except (ValueError, KeyError) as e:
        return jr(dict(error=str(e)), 400)
    except Exception as e:
        log.exception(T("API エラー: %s", "API error: %s"), request.path)
        return jr(dict(error=f"{type(e).__name__}: {e}"), 500)


async def _body(request) -> dict:
    text = await request.text()
    return json.loads(text) if text.strip() else {}


FILTER_KEYS = ("station", "season", "folder", "folder_prefix", "status", "kind", "species", "species_src", "date_from", "date_to", "assignee", "flag", "missing", "text", "include_missing", "favorite", "corrected", "det", "agree", "exclude", "boxes", "batch", "ext", "stay", "adv")


def _conv_mode(conv):
    """動画の書き出しの「MP4 に変換」: "all"（MP4 でない動画は全部）か、True（ブラウザがそのまま再生できない動画だけ）か、False（変換しない）"""
    return "all" if conv == "all" else bool(conv)


def _filters(src) -> dict:
    f = {}
    for k in FILTER_KEYS:
        v = src.get(k)
        if v not in (None, "", "all"):
            f[k] = v
    if src.get("ids"):
        v = src["ids"]
        f["ids"] = [int(x) for x in (v.split(",") if isinstance(v, str) else v) if str(x).strip()]
    return f


def page_html(name: str, language: str | None) -> str:
    """画面のページ（static/index.html、search.html）。版の番号と、いまの言語、版（公開版 / Lite / 研究用）を埋めて返す。
    言語を埋めておくのは、ページを読み込んだ瞬間から、その言語で出すため（設定が届くまで、下書きの文字が見えないように）"""
    lang_ = language if language in ("ja", "en") else lang.language()
    html = (STATIC_DIR / name).read_text(encoding="utf-8")
    return html.replace("__V__", f"{VERSION}.{BUILD}").replace("__LANG__", lang_).replace("__EDITION__", edition())


def make_app(session: Session) -> web.Application:
    app = web.Application(middlewares=[errors_mw], client_max_size=64 * 1024 * 1024)
    app["session"] = session
    app["shutdown"] = asyncio.Event()
    S = session

    def io(fn, *a):
        return asyncio.get_running_loop().run_in_executor(S.io, fn, *a)

    def user() -> str:
        return S.settings.get("user_name") or ""

    async def index(request):
        html = page_html("index.html", S.settings.get("language"))
        return web.Response(text=html, content_type="text/html", charset="utf-8", headers={"Cache-Control": "no-store"})

    async def ping(request):
        return jr(dict(app=APP_ID, version=VERSION, build=BUILD, build_time=BUILD_TIME, edition=edition(), busy=S.busy_lanes()))

    async def state(request):
        return jr(await io(S.snapshot))

    async def dialog(request):
        b = await _body(request)
        p = await dialogs.pick(b.get("kind", "folder"), b.get("initial"), b.get("name"))
        return jr(dict(path=p))

    # ---- プロジェクト ----
    async def project_open(request):
        b = await _body(request)
        if S.opening:
            raise ApiError(T("いま開いています", "A project is being opened now"))
        S.opening = True
        try:
            res = await io(S.open_project, b.get("path", ""), bool(b.get("create")), ("cross" if b.get("kind") == "cross" else None))
        finally:
            S.opening = False
        res["state"] = await io(S.snapshot)
        return jr(res)

    def _subset_ids(p, b) -> list[int]:
        """「別のフォルダへ写す」の対象: ids か、絞り込み（filters。横断の 組 など）から"""
        from .judge import build_where
        ids = [int(x) for x in (b.get("ids") or [])]
        if not ids and b.get("filters"):
            where, prm = build_where(_filters(b.get("filters") or {}))
            ids = [r[0] for r in p.db.q(f"SELECT id FROM items WHERE {where} ORDER BY rel_path", prm)]
        return ids

    async def export_subset(request):
        """選んだ対象（ids、または filters = 組などの絞り込み）を動画と判定ごと <out_dir>/<name> へ写し、そこに 調査回型 のプロジェクトを作る（裏の処理）"""
        p = S.need()
        b = await _body(request)
        ids = await io(_subset_ids, p, b)
        out = norm(str(b.get("out_dir") or "").strip())
        name = str(b.get("name") or "").strip()
        if not ids:
            raise ApiError(T("対象が選ばれていません", "No items are selected"))
        if not out:
            raise ApiError(T("写す先のフォルダを指定してください", "Choose a folder to copy to"))
        try:
            tg = await io(cross.export_target, p, out, name)
        except ValueError as e:
            raise ApiError(str(e))
        if key(tg["pdir"]) == key(str(APP_DIR)) or key(tg["dataset_dir"]) == key(str(APP_DIR)):
            raise ApiError(T("そこには写せません（プロジェクトのフォルダがアプリのフォルダになってしまう）。別のフォルダか名前を指定してください", "Cannot copy there (the project folder would become the application folder). Choose another folder or name"))
        yielded = S.bg.yield_current(("meta", "scan"))
        conv = b.get("convert")
        if conv is None:
            conv = S.settings.get("copy_convert", True)
        else:
            S.settings.update(dict(copy_convert=bool(conv)))                  # 次回の既定に
        S.bg.submit(SubsetExportJob(ids, out, b.get("copy_videos", True) is not False, name, _conv_mode(conv)), front=True)
        if yielded == "meta":
            S.bg.submit(MetaJob())
        return jr(S.jobs_status())

    async def export_files(request):
        """選んだ対象（ids）の動画・画像ファイルだけを out_dir へ写す（裏の処理）。keep_tree = 階層のまま / たたむ（<フォルダ名>_<ファイル名>）。convert = AVI などを MP4 に変換"""
        p = S.need()
        b = await _body(request)
        ids = [int(x) for x in (b.get("ids") or [])]
        out = norm(str(b.get("out_dir") or "").strip())
        if not ids:
            raise ApiError(T("対象が選ばれていません", "No items are selected"))
        if not out:
            raise ApiError(T("書き出し先のフォルダを指定してください", "Choose a folder to export to"))
        if key(out) == key(str(APP_DIR)) or (p.root and (key(out) == key(p.root) or key(out).startswith(key(p.root).rstrip("/") + "/"))):
            raise ApiError(T("そこには書き出せません（アプリのフォルダ、またはいまのプロジェクトの動画のフォルダの中）。別のフォルダを指定してください", "Cannot export there (it is the application folder, or inside the video folder of the current project). Choose another folder"))
        conv = b.get("convert")
        if conv is None:
            conv = S.settings.get("copy_convert", True)
        else:
            S.settings.update(dict(copy_convert=bool(conv)))
        yielded = S.bg.yield_current(("meta", "scan"))
        S.bg.submit(FilesOutJob(ids, out, b.get("keep_tree", True) is not False, _conv_mode(conv)), front=True)
        if yielded == "meta":
            S.bg.submit(MetaJob())
        return jr(S.jobs_status())

    async def item_reveal(request):
        """対象のファイルがあるフォルダを OS のファイル管理で開く（Windows はエクスプローラーでそのファイルを選んだ状態に）"""
        from . import files_out
        p = S.need()
        iid = int(request.match_info["id"])
        row = p.db.q1("SELECT rel_path FROM items WHERE id=?", (iid,))
        if row is None:
            raise ApiError(T("対象がありません", "The item does not exist"))
        path = p.abs_path(row["rel_path"])
        ok = await io(files_out.reveal, path)
        if not ok:
            raise ApiError(T(f"フォルダがありません: {os.path.dirname(path)}", f"The folder does not exist: {os.path.dirname(path)}"))
        return jr(dict(ok=True, path=path))

    async def fs_reveal(request):
        """フォルダ（またはファイルのあるフォルダ）を OS のファイル管理で開く（「書き出し先を開く」）"""
        from . import files_out
        b = await _body(request)
        path = norm(str(b.get("path") or ""))
        if not path or not await io(files_out.reveal, path):
            raise ApiError(T(f"フォルダがありません: {path}", f"The folder does not exist: {path}"))
        return jr(dict(ok=True))

    async def fs_prune_empty(request):
        """フォルダの下の空のフォルダを消す（ファイルは消さない。「整える」のあとに残った空の動画フォルダの片付け用）"""
        from .project import prune_empty_dirs
        b = await _body(request)
        path = norm(str(b.get("path") or ""))
        if not path or not os.path.isdir(path):
            raise ApiError(T("フォルダを指定してください", "Choose a folder"))
        if os.path.dirname(path.rstrip("/")) in ("", path.rstrip("/")):
            raise ApiError(T("ドライブの直下は指定できません", "The top of a drive cannot be chosen"))
        n = await io(prune_empty_dirs, path)
        return jr(dict(n=n, gone=not os.path.isdir(path)))

    async def export_subset_check(request):
        """「別のフォルダへ写す」の窓の表示用: 写す先の決まり（できるフォルダ・足す先・横断の名前の変更）と対象の数"""
        p = S.need()
        b = await _body(request)
        out = norm(str(b.get("out_dir") or "").strip())
        if not out:
            return jr(dict(ok=False, error=T("写す先のフォルダを指定してください", "Choose a folder to copy to")))
        try:
            tg = await io(cross.export_target, p, out, str(b.get("name") or "").strip())
        except ValueError as e:
            return jr(dict(ok=False, error=str(e)))
        n = total_bytes = None
        if b.get("ids") or b.get("filters"):
            ids = await io(_subset_ids, p, b)
            n = len(ids)

            def _bytes():
                tot = 0
                for i0 in range(0, len(ids), 900):
                    part = ids[i0:i0 + 900]
                    tot += p.db.scalar(f"SELECT COALESCE(SUM(size), 0) FROM items WHERE id IN ({','.join('?' * len(part))})", part) or 0
                return tot
            total_bytes = await io(_bytes)
        free_bytes = None
        try:                                                           # 写す先のドライブの空き（まだないフォルダなら、ある親まで上がって見る）
            d = tg["dataset_dir"]
            while d and not os.path.isdir(d):
                nd = os.path.dirname(d.rstrip("/"))
                if nd == d:
                    break
                d = nd
            if d and os.path.isdir(d):
                free_bytes = shutil.disk_usage(d).free
        except OSError:
            pass
        return jr(dict(ok=True, n=n, total_bytes=total_bytes, free_bytes=free_bytes, **tg))

    async def project_tidy(request):
        """旧形式の「名前を付けたプロジェクト」（動画は親フォルダに）を自己完結のフォルダに整える。いま開いているプロジェクトなら閉じてから整え、開き直す"""
        from .project import tidy_named_project
        b = await _body(request)
        path = norm(str(b.get("path") or (S.project.dir if S.project else "") or ""))
        if not path:
            raise ApiError(T("プロジェクトを指定してください", "Choose a project"))
        reopen = bool(S.project and key(S.project.dir) == key(path))
        if reopen:
            S.bg.stop_all()
            await io(S.close_project)
        try:
            r = await io(tidy_named_project, path)
        except (ValueError, OSError) as e:
            if reopen:
                await io(S.open_project, path, False, None)
            raise ApiError(str(e))
        rp = [x for x in S.settings.get("recent_projects", []) if x.lower() != path.lower()]
        S.settings.update(dict(recent_projects=rp))
        if reopen:
            await io(S.open_project, r["project_dir"], False, None)
        else:
            S.settings.remember_project(r["project_dir"])
        r["state"] = await io(S.snapshot)
        return jr(r)

    async def projects_recent(request):
        """最近のプロジェクトの一覧（名前・種類・この PC から見えるか）。project.json を読むだけ（NAS が眠っていると数秒かかることがあるので画面は先に出し、後から埋める）"""
        from .project import PROJECT_JSON

        def one(path: str) -> dict:
            d = dict(path=path, name=os.path.basename(os.path.dirname(path)) or path, kind="", exists=False)
            try:
                with open(os.path.join(path, PROJECT_JSON), encoding="utf-8") as fh:
                    j = json.load(fh)
                d.update(exists=True, kind=str(j.get("kind") or "season"), name=str(j.get("name") or d["name"]),
                         purpose=str((j.get("settings") or {}).get("cross_purpose") or ""), n_sources=len(j.get("sources") or []),
                         legacy=bool(j.get("root_is_parent")) and j.get("kind") != "cross")      # 旧形式（名前を付けたプロジェクト。動画は親フォルダ）→「整える」
            except Exception:
                pass
            return d
        paths = list(S.settings.get("recent_projects", []))
        return jr(dict(projects=await io(lambda: [one(x) for x in paths])))

    async def projects_forget(request):
        """最近のプロジェクトの一覧から消す（プロジェクト自体は消さない）"""
        b = await _body(request)
        path = str(b.get("path") or "")
        rp = [x for x in S.settings.get("recent_projects", []) if x.lower() != path.lower()]
        S.settings.update(dict(recent_projects=rp))
        return jr(dict(recent_projects=rp, state=await io(S.snapshot)))

    async def project_root(request):
        b = await _body(request)
        res = await io(S.set_root, b.get("path", ""))
        res["state"] = await io(S.snapshot)
        return jr(res)

    async def project_close(request):
        await io(S.close_project)
        S.state.last_project = None
        S.state.save()
        return jr(await io(S.snapshot))

    async def project_settings(request):
        b = await _body(request)
        p = S.need()
        old_pattern = p.setting("pattern")
        if "name" in b:
            p.rename(str(b.pop("name")))
        old_season = p.setting("season_name")
        s = p.update_settings(b)
        if ("pattern" in b and b["pattern"] != old_pattern) or ("season_name" in b and b["season_name"] != old_season):
            n = await io(scan_mod.apply_pattern, p)
            log.info(T("パターンを %s に変え、%d 件に当て直しました", "Pattern changed to %s and re-applied to %d items"), p.setting("pattern"), n)
        return jr(dict(settings=s, state=await io(S.snapshot)))

    # ---------- 地点のフォルダを選ぶ（station.py。1 本の動画までのフォルダの並びから、地点と調査回の階層を選ぶ） ----------
    def _level(v):
        return None if v in (None, "", "none") else int(v)

    async def station_info(request):
        p = S.need()
        return jr(await io(station.info, p))

    async def station_preview(request):
        p = S.need()
        b = await _body(request)
        return jr(await io(station.preview, p, _level(b.get("station_level")), _level(b.get("season_level"))))

    async def station_pick(request):
        p = S.need()
        b = await _body(request)
        if b.get("skip"):                              # 選ばずに閉じた: もう自動では訊かない
            await io(station.skip, p)
            return jr(dict(state=await io(S.snapshot)))
        res = await io(station.pick, p, _level(b.get("station_level")), _level(b.get("season_level")))
        log.info(T("地点のフォルダを選んだ: パターン %s、%d 件に当て直しました", "Station folders chosen: pattern %s, re-applied to %d items"), res["pattern"], res["n"])
        return jr(dict(res, state=await io(S.snapshot)))

    async def pattern_preview_api(request):
        b = await _body(request)
        p = S.need()
        rels = await io(scan_mod.sample_rel_paths, p, 10)
        return jr(dict(names=names_in(b.get("pattern", "")), rows=pattern_preview(b.get("pattern", ""), rels)))

    async def rescan(request):
        S.need()
        S.bg.submit(ScanJob())
        return jr(dict(ok=True))

    async def facets(request):
        return jr(await io(judge.facets, S.need().db))

    # ---- 一覧 ----
    async def items(request):
        p = S.need()
        q = request.query
        f = _filters(q)
        sort, desc = q.get("sort", "datetime"), q.get("desc") in ("1", "true")
        offset, limit = int(q.get("offset", 0)), min(1000, int(q.get("limit", 200)))
        rows = await io(judge.list_items, p.db, f, sort, desc, offset, limit)
        total = await io(judge.count_items, p.db, f) if q.get("count") in ("1", "true") else None
        return jr(dict(rows=rows, offset=offset, total=total, transcoding=sorted(S.transcoding_ids())))

    async def items_count(request):
        p = S.need()
        return jr(dict(total=await io(judge.count_items, p.db, _filters(request.query))))

    async def item_detail(request):
        p = S.need()
        iid = int(request.match_info["id"])
        d = await io(judge.detail, p.db, iid)
        if d is None:
            raise ApiError(T("対象がありません", "The item does not exist"), 404)
        if d.get("meta_state") != 1 and d.get("kind") == "video" and not d.get("missing"):     # メタデータがまだなら、開いたときに 1 本だけ取る（横断プロジェクトの取り込んだ動画など）
            from .jobs import ensure_meta
            got = await io(ensure_meta, p, iid, S.settings.get("ffmpeg_path", ""))
            if got and got.get("meta_state") == 1:
                d = await io(judge.detail, p.db, iid)
        d["abs_path"] = p.abs_path(d["rel_path"])
        d["exists"] = os.path.isfile(d["abs_path"])
        S.state.last_item[p.dir] = d["id"]
        return jr(d)

    async def item_index(request):
        p = S.need()
        q = request.query
        i = await io(judge.index_of, p.db, _filters(q), q.get("sort", "datetime"), q.get("desc") in ("1", "true"), int(request.match_info["id"]))
        return jr(dict(index=i))

    async def item_neighbor(request):
        p = S.need()
        q = request.query
        r = await io(judge.neighbor, p.db, _filters(q), q.get("sort", "datetime"), q.get("desc") in ("1", "true"),
                     int(request.match_info["id"]), int(q.get("step", 1)))
        return jr(dict(item=r))

    async def item_save(request):
        p = S.need()
        b = await _body(request)
        iid = int(request.match_info["id"])
        res = await io(judge.save, p.db, iid, b, user())
        S.undo_stack.append(res["history_id"])
        S.state.save()
        if "anchor_k" in b and (b.get("status") or "verified") == "verified":       # 確定したときに右の欄で選んでいた枠 = この動画の学習フレーム
            try:
                res["anchors"] = await io(train.set_anchor, p, iid, int(b["anchor_k"]) if b["anchor_k"] is not None else None, b.get("anchor_species") or None)
            except Exception as e:
                log.warning(T("学習フレームの記録に失敗 %s: %s", "Could not record the training frame %s: %s"), iid, e)
        return jr(res)

    async def item_crops_anchor(request):
        """学習フレーム（人が選んだ枠）を記録する / 消す（k = null で自動に戻す）"""
        p = S.need()
        b = await _body(request)
        try:
            an = await io(train.set_anchor, p, int(request.match_info["id"]), int(b["k"]) if b.get("k") is not None else None, b.get("species") or None)
        except ValueError as e:
            raise ApiError(str(e), 404)
        return jr(dict(anchors=an))

    async def time_apply(request):
        p = S.need()
        b = await _body(request)
        f = _filters(b.get("filters") or {})
        if b.get("ids"):
            f["ids"] = [int(x) for x in b["ids"]]
        if not f:
            raise ApiError(T("範囲が指定されていません", "No range is given"))
        off = b.get("offset_sec")
        n = await io(judge.apply_time_offset, p.db, f, int(off) if off is not None and not b.get("clear") else None, str(b.get("note") or ""), user())
        return jr(dict(n=n))

    async def item_favorite(request):
        p = S.need()
        b = await _body(request)
        await io(judge.set_favorite, p.db, int(request.match_info["id"]), bool(b.get("on")))
        return jr(dict(ok=True, favorite=bool(b.get("on"))))

    async def item_exclude(request):
        p = S.need()
        b = await _body(request)
        await io(judge.set_exclude, p.db, int(request.match_info["id"]), bool(b.get("on")))
        return jr(dict(ok=True, train_exclude=bool(b.get("on"))))

    async def items_ids(request):
        p = S.need()
        q = request.query
        return jr(dict(ids=await io(judge.list_ids, p.db, _filters(q), q.get("sort", "datetime"), q.get("desc") in ("1", "true"))))

    async def items_exts(request):
        """プロジェクトにある拡張子と数（一覧の「表示する拡張子」の品書きを開いたときに聞く）"""
        p = S.need()
        return jr(dict(exts=await io(judge.ext_counts, p.db)))

    async def items_bulk(request):
        p = S.need()
        b = await _body(request)
        ids = [int(x) for x in (b.get("ids") or [])]
        action = b.get("action")
        if action == "delete":
            res = await io(judge.delete_items, p, ids, b.get("to_trash", True))
            S.undo_stack.clear()
            return jr(res)
        if action in ("judge", "clear"):
            payload = dict(b.get("payload") or {})
            if action == "clear":
                payload = dict(species=[], status="new")
            res = await io(judge.bulk_judge, p.db, ids, payload, user())
            S.undo_stack.extend(res["history_ids"])
            S.state.save()
            return jr(dict(n=res["n"], failed=res["failed"]))
        if action not in ("favorite", "unfavorite", "exclude", "include"):
            raise ApiError(T("action が不正です", "Invalid action"))
        return jr(dict(n=await io(judge.bulk_mark, p.db, ids, action)))

    async def item_note(request):
        p = S.need()
        b = await _body(request)
        await io(judge.set_note, p.db, int(request.match_info["id"]), str(b.get("note", "")))
        return jr(dict(ok=True))

    async def undo(request):
        p = S.need()
        b = await _body(request)
        hid = b.get("history_id")
        if hid is None and S.undo_stack:
            hid = S.undo_stack.pop()
        res = await io(judge.undo, p.db, hid, user())
        if res is None:
            raise ApiError(T("取り消せる保存がありません", "There is no saved change to undo"))
        return jr(res)

    async def assign(request):
        p = S.need()
        b = await _body(request)
        n = await io(judge.set_assignee, p.db, _filters(b.get("filters") or {}), str(b.get("assignee") or ""))
        return jr(dict(n=n))

    # ---- 再生 ----
    async def prepare(request):
        S.need()
        b = await _body(request)
        iid = int(request.match_info["id"])
        res = await io(S.ensure_playable, iid, False, bool(b.get("no_mjpeg")))
        nxt = [int(x) for x in (b.get("next_ids") or [])][:int(S.settings.get("prefetch_n", 3))]
        if nxt:
            await io(S.prefetch, nxt)
            res = dict(res, next_mjpeg=await io(S.mjpeg_ids, nxt))       # 画面側が先読みする MJPEG の AVI
        return jr(res)

    async def video(request):
        p = S.need()
        iid = int(request.match_info["id"])
        it, src = await io(S.item_path, iid)
        if it["kind"] != "video":
            raise ApiError(T("動画ではありません", "This is not a video"))
        res = await io(S.ensure_playable, iid, False)
        if res.get("direct"):
            path = src
        else:
            path = media.video_cache_path(p.cache_dir("video"), it["rel_path"], S.settings.get("transcode_codec", "h264"))
            if not res.get("ready") or not os.path.isfile(path):
                return jr(dict(error=T("変換中です", "Converting"), transcoding=True), 409)
        return web.FileResponse(path, headers={"Cache-Control": "private, max-age=3600"})

    async def thumb(request):
        iid = int(request.match_info["id"])
        try:
            path = await io(S.thumb, iid)
        except ApiError:
            raise
        except Exception as e:
            log.debug(T("サムネイルの失敗 %s: %s", "Thumbnail failed %s: %s"), iid, e)
            raise ApiError(T("サムネイルを作れません", "Could not make the thumbnail"), 404)
        return web.FileResponse(path, headers={"Cache-Control": "private, max-age=86400"})

    async def image(request):
        it, src = await io(S.item_path, int(request.match_info["id"]))
        if not os.path.isfile(src):
            raise ApiError(T("ファイルがありません", "The file does not exist"), 404)
        return web.FileResponse(src, headers={"Cache-Control": "private, max-age=3600"})

    async def raw(request):
        """元のファイルそのもの（MJPEG の AVI を画面側で直接読むため。Range に対応）"""
        it, src = await io(S.item_path, int(request.match_info["id"]))
        if not os.path.isfile(src):
            raise ApiError(T("ファイルがありません", "The file does not exist"), 404)
        return web.FileResponse(src, chunk_size=1 << 20, headers={"Cache-Control": "private, max-age=3600"})

    # ---- 種リストと追加項目 ----
    async def species_get(request):
        return jr(S.need().species.to_dict())

    async def species_post(request):
        p = S.need()
        b = await _body(request)
        if "enabled" in b:
            p.species.set_enabled([str(c) for c in b["enabled"]])
        if "rows" in b:
            try:
                p.species.update(b["rows"], await io(S.taxa))
            except ValueError as e:                   # CSV 表記かキーが、ほかの種と重なっている
                raise ApiError(str(e))
        if "keys" in b:                               # 種のショートカットキーだけを決める（右の欄の「キー設定」。確認事項 154 回目）
            try:
                p.species.set_keys(b["keys"] if isinstance(b["keys"], dict) else {})
            except ValueError as e:
                raise ApiError(str(e))
        return jr(p.species.to_dict())

    async def species_add(request):
        p = S.need()
        b = await _body(request)
        if not any((b.get(k) or "").strip() for k in ("name_ja", "name_en", "name_sci")):
            raise ApiError(T("名前を入れてください", "Enter a name"))
        try:
            row = p.species.add(b, await io(S.taxa), strict=True)
        except ValueError as e:                       # 入れた CSV 表記かキーが、ほかの種と重なっている
            raise ApiError(str(e))
        return jr(dict(added=row, **p.species.to_dict()))

    async def species_check(request):
        """種の登録の窓が、入れている途中の値を確かめる（何も変えない）。row = 新しく登録する 1 種（species.check_new）、rows = 種リストの表の行（species.check_rows）"""
        p = S.need()
        b = await _body(request)
        if isinstance(b.get("rows"), list):
            return jr(p.species.check_rows([r for r in b["rows"] if isinstance(r, dict)]))
        res = p.species.check_new(b.get("row") if isinstance(b.get("row"), dict) else {})
        same = res["same"]
        return jr(dict(res, same=None if same is None else dict(code=same["code"], name_ja=same.get("name_ja") or "", name_en=same.get("name_en") or "", name_sci=same.get("name_sci") or "", enabled=int(bool(same.get("enabled"))))))

    # ---- 種の登録（確認事項 149 回目）: CSV からまとめて（ひな形 → 書き換え → 読み込み）、SpeciesNet の候補から、既定の一覧から ----
    def _import_read(b) -> dict:
        from .species import read_import
        path = norm(str(b.get("path") or "").strip())
        if not os.path.isfile(path):
            raise ApiError(T(f"ファイルがありません: {path}", f"The file does not exist: {path}"))
        try:
            return read_import(path)
        except ValueError as e:
            raise ApiError(str(e))

    async def species_template(request):
        """種リストのひな形の CSV を書く（いまの種リストの行つき）"""
        p = S.need()
        b = await _body(request)
        from .species import write_template
        path = norm(str(b.get("path") or "").strip() or os.path.join(p.dir, "exports", "species_template.csv"))
        return jr(await io(write_template, path, p.species.rows, S.settings.get("language", "ja")))

    async def species_import_preview(request):
        """CSV を読んで、いまの種リストと比べた結果だけを返す（何も変えない）"""
        p = S.need()
        d = await io(_import_read, await _body(request))
        plan = p.species.plan_import(d["rows"])
        counts = {a: sum(1 for x in plan if x["action"] == a) for a in ("new", "update", "same", "fixed", "dup")}
        return jr(dict(counts, plan=plan[:500], n=len(plan), unknown=d["unknown"], no_name=d["no_name"][:50], heads=d["heads"]))

    async def species_import(request):
        p = S.need()
        d = await io(_import_read, await _body(request))
        tx = await io(S.taxa)
        res = await io(p.species.apply_import, d["rows"], tx)
        res.pop("plan", None)
        return jr(dict(res, no_name=len(d["no_name"]), **p.species.to_dict()))

    def _species_status(p) -> dict:
        """種リストの様子: 種ごとの自動判定（SpeciesNet）での対応、使う種の数、自動判定で付く種、調査地の国"""
        tx = S.taxa()
        st = p.species.ai_status(tx)
        on = [r for r in p.species.rows if r["enabled"]]
        country = str(p.setting("country") or "").strip().upper()
        known = tx.countries() if tx else []
        return dict(available=tx is not None, source=tx.source if tx else "", country=country, country_known=(not country) or (tx is None) or country in known,
                    n_candidates=sum(1 for c in tx.candidates(country) if c["rank"] == "species") if tx else None,
                    status=st, n_species=len(p.species.rows), n_enabled=len(on), ai=[r["code"] for r in on if st[r["code"]] != "none"],
                    no_ai=[r["code"] for r in on if st[r["code"]] == "none"], classifier=str(p.setting("classifier") or "speciesnet"),
                    species_init=p.data.get("species_init") or "default", env_speciesnet=bool(detect.env_status(S.settings, S.models_dir()).get("speciesnet")))

    async def species_suggest(request):
        """学名 → 自動判定（SpeciesNet）での対応（value = どのラベルを集めるか、level = どの段で当たるか）。1 種ずつ入れる窓が、学名を打つたびに呼ぶ"""
        S.need()
        tx = await io(S.taxa)
        sci = str(request.query.get("sci") or "").strip()
        if tx is None or not sci:
            return jr(dict(available=tx is not None, value="", level=""))
        v, lv = tx.suggest(sci)
        return jr(dict(available=True, value=v, level=lv))

    async def species_status(request):
        p = S.need()
        return jr(await io(_species_status, p))

    def _title(s: str) -> str:
        """SpeciesNet の英名（小文字）を、語のはじめを大文字に（sika deer → Sika Deer。crandall's の s は大文字にしない）"""
        import re as _re
        return _re.sub(r"(^|[\s/\-(])([a-z])", lambda mm: mm.group(1) + mm.group(2).upper(), s or "")

    def _candidates(p, country: str | None) -> dict:
        tx = S.taxa()
        c = (str(p.setting("country") or "") if country is None else country).strip().upper()
        if tx is None:
            return dict(available=False, country=c, rows=[], countries=[], country_known=True, env_speciesnet=bool(detect.env_status(S.settings, S.models_dir()).get("speciesnet")))
        by_sci = {(r.get("name_sci") or "").strip().lower(): r for r in p.species.rows if (r.get("name_sci") or "").strip()}
        by_val = {(r.get("speciesnet") or "").strip().lower(): r for r in p.species.rows if (r.get("speciesnet") or "").strip()}
        rows = []
        for x in tx.candidates(c):
            r = by_sci.get(x["sci"].lower()) or by_val.get(x["value"])
            rows.append(dict(x, name=_title(x["common"]), have=(r["code"] if r else ""), on=bool(r and r["enabled"])))
        return dict(available=True, source=tx.source, country=c, countries=tx.countries(), country_known=(not c) or c in tx.countries(), rows=rows)

    async def species_candidates(request):
        """SpeciesNet が知っている種のうち、その国で除かれないもの（種リストに登録できる候補）。country を渡さなければ、プロジェクトの国"""
        p = S.need()
        return jr(await io(_candidates, p, request.query.get("country")))

    async def species_add_many(request):
        """候補の一覧から選んだ種（values = speciesnet の列の値）をまとめて登録する。defaults = true なら、既定の一覧（日本の哺乳類を中心にした 31 項目）を足す"""
        p = S.need()
        b = await _body(request)
        if b.get("defaults"):
            res = await io(p.species.add_defaults)
            return jr(dict(res, existed=0, **p.species.to_dict()))
        tx = await io(S.taxa)
        if tx is None:
            raise ApiError(T("SpeciesNet の種の一覧をまだ読めません（モデルを取ってきてから使えます）", "The species list of SpeciesNet cannot be read yet (it becomes available after the model is downloaded)"))
        want = {str(v).strip().lower() for v in (b.get("values") or []) if str(v).strip()}
        rows = [dict(name_en=_title(x["common"]) or x["sci"], name_sci=x["sci"], rank=taxa_mod.RANKS_JA.get(x["rank"], "種"), speciesnet=x["value"])
                for x in tx.candidates("") if x["value"] in want]
        res = await io(p.species.add_many, rows, tx)
        return jr(dict(res, **p.species.to_dict()))

    async def species_model(request):
        """SpeciesNet のモデルを取ってきて読み込む（裏の処理）。終わると、候補の一覧が使える"""
        S.need()
        env = detect.env_status(S.settings, S.models_dir())
        if not (env.get("fake") or env.get("speciesnet")):
            raise ApiError(T("speciesnet が入っていません。インストールの手順で環境を作り直してください", "speciesnet is not installed. Create the environment again by following the installation steps"))
        S.ml.submit(SpeciesModelJob())
        return jr(S.jobs_status())

    async def species_export(request):
        p = S.need()
        b = await _body(request)
        from .species import save_csv
        path = b.get("path") or os.path.join(p.dir, "exports", "species.csv")
        await io(save_csv, path, p.species.rows)
        return jr(dict(path=path))

    async def fields_get(request):
        return jr(S.need().fields.to_dict())

    async def fields_post(request):
        p = S.need()
        b = await _body(request)
        p.fields.update(b.get("fields") or [])
        return jr(p.fields.to_dict())

    # ---- ジョブ ----
    async def jobs(request):
        return jr(S.jobs_status())

    async def jobs_meta(request):
        S.need()
        b = await _body(request)
        ids = [int(x) for x in (b.get("ids") or [])] or None
        if b.get("redo"):
            f = _filters(b.get("filters") or {})
            where, params = judge.build_where(f)
            S.project.db.x(f"UPDATE items SET meta_state=0 WHERE id IN (SELECT id FROM items WHERE {where})", params)
        S.bg.submit(MetaJob(ids))
        return jr(S.jobs_status())

    async def jobs_stop(request):
        b = await _body(request)
        lane = b.get("lane")
        if lane in (None, "bg"):
            S.bg.stop_all()
        if lane in (None, "transcode"):
            S.tc.stop_all()
        if lane in (None, "archive"):
            S.ar.stop_all()
        if lane in (None, "ml"):
            S.ml.stop_all()
        if lane in (None, "cross"):
            cur = S.cr.status()["current"]
            if cur and cur.get("kind") == "cross_labels" and S.project and S.project.is_cross:     # 種名 CSV の読み込みを止めたら、勝手に読み直さない（読み込むボタンで）
                src = cross.source_by_name(S.project, cur.get("name") or "")
                if src is not None:
                    src["labels_paused"] = True
                    S.project.save()
            S.cr.stop_all()
        return jr(S.jobs_status())

    # ---- 保存用の変換 ----
    async def archive_plan(request):
        b = await _body(request)
        return jr(await io(S.archive_plan, _filters(b.get("filters") or {})))

    async def archive_start(request):
        p = S.need()
        b = await _body(request)
        if p.is_cross:
            raise ApiError(T("横断プロジェクトでは保存用の変換はできません（参照先の動画を書き換えてしまうため。調査回のプロジェクトで行ってください）", "Archive conversion is not available in a cross project (it would rewrite the videos of the sources; do it in the season project)"))
        if S.ar.status()["current"]:
            raise ApiError(T("保存用の変換はもう動いています", "Archive conversion is already running"))
        opts = dict(codec=b.get("codec") or p.setting("archive_codec"), crf=int(b.get("crf") or p.setting("archive_crf")),
                    original=b.get("original") or p.setting("archive_original"), move_to=b.get("move_to") or p.setting("archive_move_to"))
        p.update_settings(dict(archive_codec=opts["codec"], archive_crf=opts["crf"], archive_original=opts["original"], archive_move_to=opts["move_to"]))
        ids = [int(x) for x in (b.get("ids") or [])] or None
        if ids is None and b.get("filters"):
            ids = [r["id"] for r in await io(S.archive_targets, None, _filters(b["filters"]))] or [-1]
        S.ar.submit(ArchiveJob(ids, opts))
        return jr(S.jobs_status())

    async def archive_stop(request):
        S.ar.stop_all()
        return jr(S.jobs_status())

    # ---- 検出と種判別（第 2 段階） ----
    async def detect_plan(request):
        b = await _body(request)
        return jr(await io(S.detect_plan, _filters(b.get("filters") or {})))

    async def detect_start(request):
        p = S.need()
        b = await _body(request)
        if S.ml.status()["current"]:
            raise ApiError(T("検出はもう動いています", "Detection is already running"))
        env = detect.env_status(S.settings, S.models_dir())
        only_detect = bool(b.get("keep_classifier")) and b.get("classifier") == "none"      # 「検出のみ」（Lite ではいつも）: SpeciesNet は要らない
        if not (env["ok"] or (only_detect and env["torch"] and env["megadetector"])):
            raise ApiError(T("torch / megadetector / speciesnet が入っていません（インストール.bat で環境を作り直してください）", "torch / megadetector / speciesnet are not installed (create the environment again by following the installation steps)"))
        ps = {}
        if b.get("species_pick") in ("confidence", "count"):
            ps["species_pick"] = str(b["species_pick"])
        for k in ("md_model", "classifier", "speciesnet_model"):
            if b.get(k) not in (None, ""):
                if k == "classifier" and b.get("keep_classifier"):      # 「検出のみ」: 今回だけ分類器なしで、設定は変えない
                    continue
                ps[k] = str(b[k])
        if "country" in b:
            ps["country"] = str(b.get("country") or "").strip().upper()[:3]
        for k in ("frame_first_sec", "frame_first_fps", "animal_threshold", "person_threshold", "species_p1", "species_p2", "crop_min_gap_sec", "species_empty_p"):
            if b.get(k) not in (None, ""):
                ps[k] = float(b[k])
        if "frame_interval_sec" in b:          # 空か auto なら自動（GPU 0.2 秒 / CPU 0.5 秒）
            v = b.get("frame_interval_sec")
            try:
                f = float(v)
            except (TypeError, ValueError):
                f = 0.0
            ps["frame_interval_sec"] = f if f > 0 else "auto"
            ps["frame_interval_fixed"] = f > 0
        for k in ("animal_min_frames", "person_min_frames", "species_k", "max_crops", "crop_per_frame", "detect_image_size"):
            if b.get(k) not in (None, ""):
                ps[k] = int(b[k])
        for k in ("save_features", "detect_skip_verified"):
            if k in b:
                ps[k] = bool(b[k])
        if ps:
            p.update_settings(ps)
        ch = {}
        if b.get("device") in ("auto", "cuda", "mps", "cpu") and b["device"] != S.settings.get("device"):
            ch["device"] = b["device"]
            if S._hub is not None and S._hub.device is not None:      # 機器を変えたらモデルを読み直す
                S._hub.unload()
                S._hub.device = None
        if b.get("batch_size"):
            ch["batch_size"] = int(b["batch_size"])
        if ch:
            S.settings.update(ch)
        ids = [int(x) for x in (b.get("ids") or [])] or None
        if ids is None and b.get("filters"):
            where, params = judge.build_where(_filters(b["filters"]))
            ids = [r["id"] for r in p.db.q(f"SELECT id FROM items WHERE {where}", params)] or [-1]
        opts = dict(redo=bool(b.get("redo")), include_verified=bool(b.get("include_verified")), use_existing=bool(b.get("use_existing")))
        if b.get("keep_classifier") and b.get("classifier"):
            opts["classifier"] = str(b["classifier"])                 # 今回だけこの分類器（「検出のみ」= none）。設定は変えていない
        if ids and opts["redo"] and not opts["use_existing"]:
            await io(detect.clear_detections, p.db, ids)
        S.ml.submit(DetectJob(ids, opts))
        return jr(S.jobs_status())

    async def detect_stop(request):
        S.ml.stop_all()
        return jr(S.jobs_status())

    async def detect_env(request):
        return jr(detect.env_status(S.settings, S.models_dir()))

    async def detect_eval(request):
        p = S.need()
        b = await _body(request)
        return jr(await io(detect.evaluate, p, _filters(b.get("filters") or {})))

    async def detect_eval_csv(request):
        p = S.need()
        b = await _body(request)
        # 名前に時刻まで入れる（日付だけだと、同じ日に 2 回書き出すと前のものが上書きされた。学習の前・後を書き出す使い方で困る）
        path = b.get("path") or os.path.join(p.dir, "exports", f"agreement_{__import__('datetime').datetime.now().strftime('%Y-%m-%d_%H%M%S')}.csv")
        return jr(await io(detect.export_evaluation, p, path, _filters(b.get("filters") or {}), S.settings.get("language", "ja")))

    async def judge_eval_prior(request):
        p = S.need()
        b = await _body(request)
        return jr(await io(judge.evaluate_prior, p, _filters(b.get("filters") or {}), (str(b.get("by") or "").strip() or None)))

    async def judge_eval_prior_csv(request):
        p = S.need()
        b = await _body(request)
        path = b.get("path") or os.path.join(p.dir, "exports", f"prior_agreement_{__import__('datetime').datetime.now().strftime('%Y-%m-%d_%H%M%S')}.csv")
        return jr(await io(judge.export_prior_evaluation, p, path, _filters(b.get("filters") or {}), (str(b.get("by") or "").strip() or None), S.settings.get("language", "ja")))

    # ---- 追加学習（第 3 段階） ----
    # ---- キャッシュ（再生用の変換・サムネイル・枠の画像・特徴量）の大きさと削除 ----
    async def cache_info(request):
        p = S.need()

        def sizes():
            out = {}
            for kind in ("video", "thumb", "crops", "features"):
                d = p.cache_dir(kind)
                total = n = 0
                for root, _, files in os.walk(d):
                    for f in files:
                        try:
                            total += os.path.getsize(os.path.join(root, f)); n += 1
                        except OSError:
                            pass
                out[kind] = dict(bytes=total, n=n)
            try:
                du = shutil.disk_usage(p.root or p.dir)
                out["disk"] = dict(free=du.free, total=du.total)
            except OSError:
                out["disk"] = None
            return out
        return jr(await io(sizes))

    async def cache_clear(request):
        p = S.need()
        b = await _body(request)
        kinds = [k for k in (b.get("kinds") or []) if k in ("video", "thumb", "crops", "features")]

        def clear():
            freed = 0
            for kind in kinds:
                d = p.cache_dir(kind)
                for root, _, files in os.walk(d):
                    for f in files:
                        fp = os.path.join(root, f)
                        try:
                            freed += os.path.getsize(fp); os.remove(fp)
                        except OSError:
                            pass
                if kind == "crops":
                    for root, dirs, _ in os.walk(d, topdown=False):
                        for dd in dirs:
                            try:
                                os.rmdir(os.path.join(root, dd))
                            except OSError:
                                pass
                if kind == "features":          # 特徴量を消したら、種判別は付け直しが要る状態に
                    p.db.x("UPDATE items SET cls_state=0 WHERE cls_state=1")
            return dict(freed=freed)
        return jr(await io(clear))

    async def train_plan(request):
        return jr(await io(S.train_plan))

    async def train_sources(request):
        """材料に加える候補のプロジェクトの様子（確認済み・学習に使える・特徴量・地点・種）"""
        p = S.need()
        b = await _body(request)
        paths = [str(x) for x in (b.get("paths") or []) if str(x).strip()][:20]
        return jr(dict(sources=await io(lambda: [train.source_info(p, x) for x in paths])))

    async def train_start(request):
        p = S.need()
        b = await _body(request)
        if S.ml.status()["current"]:
            raise ApiError(T("検出か学習がもう動いています", "Detection or training is already running"))
        sources = []
        for x in (b.get("sources") or [])[:20]:
            info = await io(train.source_info, p, str(x))
            if not info.get("ok"):
                raise ApiError(info.get("error") or T(f"プロジェクトを開けません: {x}", f"Cannot open the project: {x}"))
            if info.get("same"):
                continue
            if info.get("mismatch"):
                raise ApiError(T(f"{info['name']} は別の SpeciesNet（{info.get('speciesnet_model')}）の設定なので一緒に学習できません", f"{info['name']} is set to a different SpeciesNet ({info.get('speciesnet_model')}), so they cannot be trained together"))
            sources.append(str(x))
        kind = "B" if b.get("kind") == "B" else "A"
        env = detect.env_status(S.settings, S.models_dir())
        if kind == "B" and not env["ok"]:
            raise ApiError(T("torch / speciesnet が入っていません（方式 B には要ります）", "torch / speciesnet are not installed (method B needs them)"))
        if kind == "B" and env.get("fake") and os.environ.get("TRAPNOTE_FAKE_ML") != "torch":
            raise ApiError(T("偽のモデルでは方式 B は使えません", "Method B cannot be used with the stand-in models"))
        name = train.safe_model_name(b.get("name") or f"{kind}_{time.strftime('%Y%m%d_%H%M')}")
        if os.path.isdir(os.path.join(train.models_root(p), name)) and not b.get("overwrite"):
            raise ApiError(T(f"同じ名前のモデルがあります: {name}", f"A model with the same name exists: {name}"))
        ps = {}
        for k in ("train_min_conf", "train_weight_hard", "train_holdout_frac", "train_base_mix", "train_lr_b", "train_unfreeze"):
            if b.get(k) not in (None, ""):
                ps[k] = float(b[k])
        for k in ("train_min_per_class", "train_max_per_class", "train_epochs_b", "train_batch_b", "train_seed"):
            if b.get(k) not in (None, ""):
                ps[k] = int(b[k])
        for k in ("train_use_empty", "train_drop_static", "train_check_agree"):
            if k in b:
                ps[k] = bool(b[k])
        if b.get("train_frames") in ("one", "one_plus", "all"):
            ps["train_frames"] = str(b["train_frames"])
        if "train_final_without_holdout" in b:
            ps["train_final_without_holdout"] = bool(b["train_final_without_holdout"])
        if ps:
            p.update_settings(ps)
        if b.get("device") in ("auto", "cuda", "mps", "cpu") and b["device"] != S.settings.get("device"):
            S.settings.update(dict(device=b["device"]))
            if S._hub is not None and S._hub.device is not None:
                S._hub.unload()
                S._hub.device = None
        opts = dict(kind=kind, holdout_stations=[str(x) for x in (b.get("holdout_stations") or [])] or None, sources=sources,
                    holdout_batches=[str(x) for x in (b.get("holdout_batches") or []) if str(x)])
        if kind == "B" and b.get("init_from"):
            init = train.safe_model_name(str(b["init_from"]))
            if init == name:
                raise ApiError(T("出発点のモデルと同じ名前は付けられません", "The model cannot have the same name as its starting model"))
            info = train.model_info(p, init)          # なければ FileNotFoundError → 404 相当
            if info.get("kind") != "B":
                raise ApiError(T(f"出発点にできるのは方式 B のモデルだけです: {init}", f"Only a method B model can be the starting model: {init}"))
            opts["init_from"] = init
        S.ml.submit(TrainJob(opts, name))
        return jr(dict(name=name, **S.jobs_status()))

    async def train_stop(request):
        S.ml.stop_all()
        return jr(S.jobs_status())

    async def train_models(request):
        p = S.need()
        return jr(dict(models=await io(train.list_models, p), classifier=p.setting("classifier")))

    async def train_models_delete(request):
        p = S.need()
        b = await _body(request)
        name = train.safe_model_name(str(b.get("name") or ""))
        if p.setting("classifier") == f"local:{name}":
            p.update_settings(dict(classifier="speciesnet"))
            if S._hub is not None:
                S._hub.set_local(p, "speciesnet")
        return jr(dict(ok=await io(train.delete_model, p, name)))

    async def train_use(request):
        """判定に使う分類器を替える（speciesnet / local:<名前>）。reclassify なら特徴量から判定を付け直す"""
        p = S.need()
        b = await _body(request)
        want = str(b.get("classifier") or "speciesnet")
        if want.startswith("local:") and train.model_folder(p, want[6:]) is None:
            raise ApiError(T(f"モデルがありません: {want}", f"The model does not exist: {want}"))
        p.update_settings(dict(classifier=want))
        if b.get("reclassify"):
            if S.ml.status()["current"]:
                raise ApiError(T("検出か学習がもう動いています", "Detection or training is already running"))
            if b.get("device") in ("auto", "cuda", "mps", "cpu") and b["device"] != S.settings.get("device"):
                S.settings.update(dict(device=b["device"]))
                if S._hub is not None and S._hub.device is not None:
                    S._hub.unload()
                    S._hub.device = None
            ids = None
            if b.get("filters"):
                where, params = judge.build_where(_filters(b["filters"]))
                ids = [r["id"] for r in p.db.q(f"SELECT id FROM items WHERE {where}", params)] or [-1]
            S.ml.submit(ReclassifyJob(ids, want))
        return jr(dict(classifier=want, **S.jobs_status()))

    async def train_result(request):
        p = S.need()
        name = train.safe_model_name(request.query.get("name") or "")
        d = train.model_folder(p, name)
        if d is None:
            raise ApiError(T("モデルがありません", "The model does not exist"), 404)
        with open(os.path.join(d, "model.json"), encoding="utf-8") as fh:
            return jr(json.load(fh))

    async def train_models_share(request):
        p = S.need()
        b = await _body(request)
        return jr(dict(path=await io(train.share_model, p, str(b.get("name") or ""))))

    async def bulk_verify(request):
        p = S.need()
        b = await _body(request)
        f = _filters(b.get("filters") or {})
        if b.get("count_only"):
            # n_unboxed = 対象のうち、検出で枠が付かなかった動画（抜き取りの確認を勧めるかどうかを、画面が決める）
            return jr(dict(n=await io(judge.bulk_verify_count, p.db, f), n_unboxed=await io(spot.pool_count, p.db, f)))
        n = await io(judge.bulk_verify, p.db, f, user())
        return jr(dict(n=n))

    # ---------- 抜き取りの確認（一括確定の前に、枠が付かなかった動画から無作為に選んで目で確かめる。spot.py） ----------
    async def spot_status(request):
        p = S.need()
        return jr(await io(spot.status, p))

    async def spot_start(request):
        p = S.need()
        b = await _body(request)
        return jr(await io(spot.start, p, _filters(b.get("filters") or {}), b.get("n"), user()))

    async def spot_finish(request):
        p = S.need()
        return jr(await io(spot.finish, p, user()))

    async def spot_cancel(request):
        p = S.need()
        return jr(await io(spot.cancel, p))

    async def detect_labels(request):
        """SpeciesNet のラベル → 種コードの対応表（分類器を読み込んだあとだけ）"""
        p = S.need()
        hub = S._hub
        if hub is None or not hub.labels:
            raise ApiError(T("SpeciesNet をまだ読み込んでいません（自動判定を一度動かしてください）", "SpeciesNet is not loaded yet (run Auto ID once)"))
        codes = detect.build_label_map(hub.labels, p.species.rows)
        out: dict[str, list[str]] = {}
        for lab, c in zip(hub.labels, codes):
            parts = lab.split(";")
            name = (parts[6] if len(parts) > 6 and parts[6] else " ".join(x for x in parts[4:6] if x)) or lab
            out.setdefault(c, []).append(name)
        return jr(dict(n=len(hub.labels), model=hub.classifier_name, map={c: dict(n=len(v), names=v[:40]) for c, v in out.items()}))

    async def item_detections(request):
        S.need()
        return jr(await io(S.detections_of, int(request.match_info["id"])))

    async def item_boxes(request):
        p = S.need()
        b = await _body(request)
        return jr(await io(detect.save_boxes, p, int(request.match_info["id"]), list(b.get("boxes") or [])))

    async def item_crops(request):
        """学習に使う枠（最大 12 枚）の一覧と、学習から外した枠"""
        p = S.need()
        try:
            return jr(await io(train.item_crops, p, int(request.match_info["id"])))
        except ValueError as e:
            raise ApiError(str(e), 404)

    async def item_crop_image(request):
        p = S.need()
        iid, k = int(request.match_info["id"]), int(request.match_info["k"])
        path = await io(train.ensure_item_crop, p, iid, k)
        if not path:
            raise ApiError(T("枠の画像を作れません", "Could not make the image of the box"), 404)
        return web.FileResponse(path, headers={"Cache-Control": "private, max-age=86400"})

    async def item_crops_exclude(request):
        p = S.need()
        b = await _body(request)
        try:
            ks = [int(x) for x in (b.get("ks") if b.get("ks") is not None else [b.get("k")])]
            ex = await io(train.set_crop_excluded, p, int(request.match_info["id"]), ks, bool(b.get("excluded", True)))
        except (ValueError, TypeError) as e:
            raise ApiError(str(e))
        return jr(dict(excluded=ex))

    # ---- 書き出しと取り込み ----
    async def export_csv(request):
        p = S.need()
        b = await _body(request)
        f = _filters(b.get("filters") or {})
        path = b.get("path") or os.path.join(p.dir, "exports", f"{export_mod.season_tag(p)}trapnote_export.csv")
        # 滞在時間の列: 「滞在時間」を出して使っている人の CSV には、まだ測っていないプロジェクトでも入れる（調査回ごとの CSV の列がそろうように）。それ以外は、計測があるプロジェクトだけ
        res = await io(export_mod.export_csv, p, path, f, S.settings.get("language", "ja"), not b.get("judged_only"), True if S.settings.get("stay_panel") else None)
        if b.get("records"):
            rp = os.path.splitext(path)[0] + "_records.csv"
            res["records"] = await io(export_mod.export_records_csv, p, rp, f)
        return jr(res)

    # ---- 有効範囲の枠と、滞在時間の手動計測（trapnote/stay.py。areacheck から移した機能） ----
    async def item_stay(request):
        p = S.need()
        return jr(await io(stay_mod.item_stay, p.db, int(request.match_info["id"])))

    async def item_stay_save(request):
        p = S.need()
        b = await _body(request)
        return jr(await io(stay_mod.save_stay, p.db, int(request.match_info["id"]), b, user()))

    async def item_area_save(request):
        p = S.need()
        b = await _body(request)
        iid = int(request.match_info["id"])
        if b.get("delete"):
            return jr(await io(stay_mod.delete_area, p.db, iid))
        return jr(await io(stay_mod.save_area, p.db, iid, b, user()))

    async def export_stay(request):
        p = S.need()
        b = await _body(request)
        dest = norm(b.get("path") or os.path.join(p.dir, "exports", "staytime"))
        ffmpeg, _ = media.find_ffmpeg(S.settings.get("ffmpeg_path", ""))
        return jr(await io(stay_mod.export, p, dest, _filters(b.get("filters") or {}), bool(b.get("include_unmeasured")),
                           b.get("areas", True) is not False, b.get("stills", True) is not False, ffmpeg))

    async def export_md_json(request):
        p = S.need()
        b = await _body(request)
        path = b.get("path") or os.path.join(p.dir, "exports", "detections_md.json")
        return jr(await io(detect.export_md_json, p, path, _filters(b.get("filters") or {})))

    async def export_timelapse(request):
        p = S.need()
        b = await _body(request)
        path = b.get("path") or os.path.join(p.root or p.dir, f"{os.path.basename(p.root or p.dir)}.ddb")
        res = await io(timelapse.export_timelapse, p, path, _filters(b.get("filters") or {}), "flags" if b.get("species_style") == "flags" else "choice",
                       b.get("include_fields", True), b.get("use_corrected", True), S.settings.get("language", "ja"))
        return jr(res)

    async def export_index(request):
        p = S.need()
        return jr(await io(export_mod.write_index_csv, p))

    # ---- Camtrap DP 形式の書き出し（確認事項 140 回目） ----
    async def camtrapdp_info(request):
        p = S.need()
        return jr(await io(camtrapdp.info, p, user()))

    async def camtrapdp_template(request):
        p = S.need()
        b = await _body(request)
        path = norm(str(b.get("path") or "").strip() or os.path.join(p.dir, "exports", "stations_template.csv"))
        return jr(await io(camtrapdp.write_template, p, path))

    async def camtrapdp_stations(request):
        p = S.need()
        b = await _body(request)
        path = norm(str(b.get("path") or "").strip())
        if not os.path.isfile(path):
            raise ApiError(T(f"ファイルがありません: {path}", f"The file does not exist: {path}"))
        try:
            return jr(await io(camtrapdp.import_stations, p, path))
        except ValueError as e:
            raise ApiError(str(e))

    async def camtrapdp_check(request):
        """書き出す前の検査（何も書かない）: 必須の項目のうち足りないもの（missing）と、知らせておくこと（warnings）。窓が、項目を入れるたびに呼ぶ（確認事項 148 回目）"""
        p = S.need()
        b = await _body(request)
        f = _filters(b.get("filters") or {})
        try:
            return jr(await io(lambda: camtrapdp.precheck(p, f, b.get("meta") or {}, user())))
        except ValueError as e:
            raise ApiError(str(e))

    async def export_camtrapdp(request):
        """必須の項目が足りなければ、何も書かずに blocked = True と missing を返す（エラーにはしない。窓が、足りない項目を並べて見せる）"""
        p = S.need()
        b = await _body(request)
        out = norm(str(b.get("out_dir") or "").strip() or os.path.join(p.dir, "exports", "camtrap-dp"))
        f = _filters(b.get("filters") or {})
        try:
            return jr(await io(lambda: camtrapdp.export_camtrapdp(p, out, f, b.get("meta") or {}, user())))
        except ValueError as e:
            raise ApiError(str(e))

    # ---- 再現用のスクリプト（repro.py。画面で行った自動の処理を、同じ設定でやり直せる Python のスクリプトにする） ----
    async def export_script(request):
        p = S.need()
        b = await _body(request)
        model = str(b.get("model") or "").strip() or None                  # 追加学習のモデルの名前（あれば、その学習をやり直す手順も入れる）
        path = norm(str(b.get("path") or "").strip()) if str(b.get("path") or "").strip() else None
        classifier = "none" if b.get("classifier") == "none" else None      # Lite（検出だけ）からは none
        try:
            return jr(await io(lambda: repro.export_script(p, S.settings, model, path, classifier)))
        except (ValueError, FileNotFoundError) as e:
            raise ApiError(str(e))

    async def import_preview(request):
        b = await _body(request)
        path = norm(b.get("path", ""))
        if not os.path.isfile(path):
            raise ApiError(T(f"CSV がありません: {path}", f"The CSV does not exist: {path}"))
        return jr(await io(export_mod.csv_preview, path, 6, S.project.fields.fields if S.project else None))      # 項目の列の当たり（guess.fields）も返す

    async def import_values(request):
        b = await _body(request)
        return jr(await io(export_mod.csv_values, norm(b.get("path", "")), b.get("column", ""), 200, S.project.species if S.project else None))

    async def import_csv(request):
        p = S.need()
        b = await _body(request)
        res = await io(lambda: export_mod.import_csv(p, norm(b.get("path", "")), list(b.get("path_cols") or []), b.get("species_col") or "",
                                                     b.get("datetime_col") or None, b.get("mapping") or {}, user(), bool(b.get("overwrite_verified")), b.get("corrected_col") or None,
                                                     bool(b.get("as_verified")),
                                                     field_cols={str(k): str(v) for k, v in (b.get("field_cols") or {}).items() if v}, fields_only=bool(b.get("fields_only"))))
        return jr(res)

    # ---- YOLO 形式の学習データ（<種>/images + <種>/labels） ----
    async def yolo_preview(request):
        p = S.need()
        return jr(await io(yolo.preview, p))

    async def yolo_import(request):
        p = S.need()
        b = await _body(request)
        mapping = {str(k): (str(v) if v else None) for k, v in (b.get("mapping") or {}).items()}
        S.bg.submit(YoloImportJob(mapping, dict(as_verified=b.get("as_verified", True), set_station=b.get("set_station", True), overwrite_verified=b.get("overwrite_verified"), station_only=b.get("station_only")), user()), front=True)
        return jr(S.jobs_status())

    # ---- 横断プロジェクト ----
    def need_cross():
        p = S.need()
        if not p.is_cross:
            raise ApiError(T("横断プロジェクトではありません", "This is not a cross project"))
        return p

    def labels_job_queued(name: str) -> bool:
        st = S.cr.status()
        return any(j and j["kind"] == "cross_labels" and j.get("name") == name for j in [st["current"]] + st["queued"])

    def submit_labels(p, name: str) -> None:
        if not labels_job_queued(name):
            S.cr.submit(LabelsJob(name, p.dir), front=True)

    async def cross_info(request):
        p = need_cross()
        t0 = time.time()
        sources = await io(cross.sources_info, p)
        t_src = time.time() - t0
        paused = {s["name"] for s in p.sources() if s.get("labels_paused")}
        for s in sources:                                   # 種名 CSV をまだ読んでいない親フォルダ参照は裏で読む（画面は待たない。止めたものは「読み込む」を押すまで読まない）
            lab = s.get("labels") or {}
            if lab.get("pending"):
                if s["name"] in paused:
                    lab["paused"] = True
                elif not labels_job_queued(s["name"]):
                    S.cr.submit(LabelsJob(s["name"], p.dir), front=True)
                lab["reading"] = labels_job_queued(s["name"])
        cat = p.data.get("catalog") or None
        if cat:
            cat = {k: v for k, v in cat.items() if k != "code_names"}
        t1 = time.time()
        cst = await io(cross.catalog_status, p)
        t_cst = time.time() - t1
        t2 = time.time()
        out = dict(sources=sources, imports=p.data.get("imports") or [], project=p.to_dict(), catalog=cat, catalog_status=cst,
                   n_catalog=int(p.db.scalar("SELECT COUNT(*) FROM catalog") or 0), n_items=int(p.db.scalar("SELECT COUNT(*) FROM items") or 0),
                   n_sync=int(p.db.scalar("SELECT COUNT(*) FROM items WHERE src_id IS NOT NULL") or 0),
                   n_label_map=len(cross.label_map(p)), label_map_at=p.data.get("label_map_at"),
                   batches=await io(cross.batches_info, p), eval_batches=cross.eval_batches(p), models=await io(train.list_models, p), classifier=p.setting("classifier"))
        total = time.time() - t0
        if total > 2:                                       # 遅いときは内訳を残す（NAS の応答が遅いときの切り分け用）
            log.info(T("横断の窓の読み込みに %.1f 秒（参照先 %.1f / カタログの状態 %.1f / その他 %.1f）: %s", "Loading the cross window took %.1f s (sources %.1f / catalog status %.1f / other %.1f): %s"), total, t_src, t_cst, time.time() - t2,
                     "; ".join(T(f"{x['name']}: {x.get('_elapsed', '?')} 秒", f"{x['name']}: {x.get('_elapsed', '?')} s") for x in sources))
        return jr(out)

    async def cross_report(request):
        """組（gold など）の評価: 既存の判定（CSV・調査回のプロジェクト）と AI の判定を、目視（確認済み）と比べる"""
        p = need_cross()
        b = await _body(request)
        return jr(await io(cross.batch_report, p, str(b.get("batch") or "")))

    async def cross_sources_refresh(request):
        """参照先を見直す（NAS のキャッシュを捨てて今見る）"""
        p = need_cross()
        r = await io(cross.refresh_sources, p)
        return jr(r)

    async def cross_eval_batches(request):
        """評価用の組（学習には使わない）を決める"""
        p = need_cross()
        b = await _body(request)
        return jr(dict(eval_batches=cross.set_eval_batches(p, b.get("batches") or [])))

    async def cross_labels(request):
        """種名の対応表の画面の元（表記・本数・自動の当たり・いまの対応）"""
        p = need_cross()
        r = await io(cross.label_candidates, p)
        paused = {s["name"] for s in p.sources() if s.get("labels_paused")}
        for name in r["pending"]:                       # CSV をまだ読んでいない参照先は裏で読む（止めてあるものは除く）
            if name not in paused:
                submit_labels(p, name)
        r["paused"] = sorted(set(r["pending"]) & paused)
        return jr(dict(r, species=p.species.to_dict()))

    async def cross_labels_read(request):
        """種名 CSV の読み込みを（止めてあっても）始める"""
        p = need_cross()
        b = await _body(request)
        name = str(b.get("name") or "")
        src = cross.source_by_name(p, name)
        if src is None:
            raise ApiError(T(f"参照先がありません: {name}", f"The source does not exist: {name}"))
        src.pop("labels_paused", None)
        p.save()
        submit_labels(p, name)
        return jr(S.jobs_status())

    async def cross_labels_import(request):
        """別のプロジェクトから種名の対応表を持ってくる（こちらにない表記だけ / 上書き）"""
        p = need_cross()
        b = await _body(request)
        try:
            r = await io(cross.import_label_map, p, str(b.get("path") or ""), bool(b.get("overwrite")))
        except (ValueError, FileNotFoundError) as e:
            raise ApiError(str(e))
        return jr(dict(r, species=p.species.to_dict(), state=await io(S.snapshot)))

    async def cross_labels_save(request):
        p = need_cross()
        b = await _body(request)
        try:
            r = await io(cross.set_label_map, p, b.get("map") or {})
        except ValueError as e:
            raise ApiError(str(e))
        if b.get("rebuild") and p.sources():
            S.cr.submit(CatalogBuildJob("auto", p.dir), front=True)
        return jr(dict(r, jobs=S.jobs_status(), species=p.species.to_dict(), state=await io(S.snapshot)))

    async def cross_source_add(request):
        p = need_cross()
        b = await _body(request)
        try:
            r = await io(cross.add_source, p, str(b.get("path") or ""), (str(b.get("name") or "").strip() or None), (str(b.get("labels_csv") or "").strip() or None))
        except (ValueError, FileNotFoundError) as e:
            raise ApiError(str(e))
        return jr(dict(r, state=await io(S.snapshot)))

    async def cross_source_labels(request):
        p = need_cross()
        b = await _body(request)
        try:
            r = await io(cross.set_source_labels, p, str(b.get("name") or ""), (str(b.get("labels_csv") or "").strip() or None), False)
        except (ValueError, FileNotFoundError) as e:
            raise ApiError(str(e))
        return jr(r)

    async def cross_source_remove(request):
        p = need_cross()
        b = await _body(request)
        try:
            r = await io(cross.remove_source, p, str(b.get("name") or ""))
        except ValueError as e:
            raise ApiError(str(e))
        return jr(dict(r, state=await io(S.snapshot)))

    async def cross_plan(request):
        p = need_cross()
        b = await _body(request)
        try:
            return jr(await io(cross.plan, p, b.get("params") or {}))
        except (ValueError, FileNotFoundError) as e:
            raise ApiError(str(e))

    async def cross_import(request):
        p = need_cross()
        b = await _body(request)
        spec = dict(mode=b.get("mode") or "select", params=b.get("params") or {}, ids=b.get("ids") or [], filters=b.get("filters") or {})
        if spec["mode"] == "project":                       # 別のプロジェクトの動画を組として（projects = [{path, batch, unit, eval}]。古い形の path / unit / eval も 1 つとして）
            raw = b.get("projects") if isinstance(b.get("projects"), list) else [dict(path=b.get("path"), batch=b.get("batch"), unit=b.get("unit"), eval=b.get("eval"))]
            entries = [dict(path=norm(str(e.get("path")).strip()), batch=str(e.get("batch") or "").strip(), unit=str(e.get("unit") or ""), eval=(None if e.get("eval") is None else bool(e.get("eval"))))
                       for e in raw if isinstance(e, dict) and str(e.get("path") or "").strip()]
            if not entries:
                raise ApiError(T("プロジェクトのフォルダを指定してください", "Choose the project folder"))
            spec.update(projects=entries, path=entries[0]["path"], unit=entries[0]["unit"], eval=entries[0]["eval"])
        yielded = S.bg.yield_current(("meta", "scan"))      # メタデータの取得や動画の確認の後ろで待たない（取得は列の最後でやり直す。確認は「更新」で）
        S.bg.submit(CrossImportJob(spec, str(b.get("batch") or "").strip()), front=True)
        if yielded == "meta":
            S.bg.submit(MetaJob())
        return jr(S.jobs_status())

    async def cross_items_remove(request):
        """取り込んだ対象を外す: batch（組。"" は組なし）/ filters / all。動画本体には触らない"""
        p = need_cross()
        b = await _body(request)
        spec = dict(batch=(str(b["batch"]) if b.get("batch") is not None else None), filters=_filters(b.get("filters") or {}) if b.get("filters") else None, all=bool(b.get("all")),
                    drop_log=bool(b.get("drop_log")))                      # drop_log: その組の取り込みの記録も消す（「組を消す」）
        if spec["batch"] is None and spec["filters"] is None and not spec["all"]:
            raise ApiError(T("外す対象（組・絞り込み・全部）を指定してください", "Specify what to remove (a batch, a filter or everything)"))
        yielded = S.bg.yield_current(("meta", "scan"))
        S.bg.submit(CrossRemoveJob(spec), front=True)
        if yielded == "meta":
            S.bg.submit(MetaJob())
        S.undo_stack.clear()
        return jr(S.jobs_status())

    async def cross_imports_remove(request):
        """取り込みの記録（project.json の imports）を消す: at（記録の日時）/ batch / all。動画も組もそのまま"""
        p = need_cross()
        b = await _body(request)
        r = await io(cross.remove_import_records, p, (int(b["index"]) if b.get("index") is not None else None), (str(b["batch"]) if b.get("batch") is not None else None), bool(b.get("all")),
                     (str(b["at"]) if b.get("at") else None))
        return jr(r)

    async def cross_catalog_files_out(request):
        """目録から選んだ動画（絞り込み + 選び方。取り込まない）のファイルだけを out_dir へ書き出す（裏の処理。右クリックの「動画ファイルを書き出す」と同じ FilesOutJob）"""
        p = need_cross()
        b = await _body(request)
        out = norm(str(b.get("out_dir") or "").strip())
        if not out:
            raise ApiError(T("書き出し先のフォルダを指定してください", "Choose a folder to export to"))
        if key(out) == key(str(APP_DIR)):
            raise ApiError(T("そこには書き出せません（アプリのフォルダ）。別のフォルダを指定してください", "Cannot export there (the application folder). Choose another folder"))
        f, params = b.get("filters") or {}, b.get("params") or {}
        smp = await io(cross.catalog_sample, p, f, params, b.get("exclude_imported", False) is True)
        if not smp["ids"]:
            raise ApiError(T("選ばれる動画がありません（母集団が空です）", "No videos would be selected (the population is empty)"))
        rows = await io(cross.catalog_files, p, smp["ids"])
        conv = b.get("convert")
        if conv is None:
            conv = S.settings.get("copy_convert", True)
        else:
            S.settings.update(dict(copy_convert=bool(conv)))
        yielded = S.bg.yield_current(("meta", "scan"))
        S.bg.submit(FilesOutJob([], out, b.get("keep_tree", True) is not False, _conv_mode(conv), rows=rows), front=True)
        if yielded == "meta":
            S.bg.submit(MetaJob())
        return jr(S.jobs_status())

    async def cross_sources_add_under(request):
        p = need_cross()
        b = await _body(request)
        try:
            r = await io(cross.add_sources_under, p, str(b.get("path") or ""), (str(b.get("labels_csv") or "").strip() or None))
        except (ValueError, FileNotFoundError) as e:
            raise ApiError(str(e))
        return jr(dict(r, state=await io(S.snapshot)))

    async def cross_catalog_build(request):
        """mode: auto（対応表だけ変わっていれば当て直し、それ以外は作り直し）/ full / remap。scan_folders を渡せば設定 catalog_scan_folders を更新してから"""
        p = need_cross()
        b = await _body(request)
        if "scan_folders" in b:
            p.update_settings(dict(catalog_scan_folders=bool(b.get("scan_folders"))))
        mode = str(b.get("mode") or "full")
        S.cr.submit(CatalogBuildJob(mode if mode in ("auto", "full", "remap") else "full", p.dir), front=True)
        return jr(S.jobs_status())

    async def cross_catalog_import_from(request):
        """別の横断プロジェクト（フォルダ）からカタログを持ってくる"""
        p = need_cross()
        b = await _body(request)
        path = str(b.get("path") or "").strip()
        if not path:
            raise ApiError(T("横断プロジェクトのフォルダを指定してください", "Choose the folder of the cross project"))
        try:
            prep = await io(cross.prepare_catalog_import, p, path)          # 参照先・対応表・種リストはその場で（開いているプロジェクトに）
        except (ValueError, FileNotFoundError) as e:
            raise ApiError(str(e))
        S.cr.submit(CatalogImportJob(path, p.dir), front=True)             # 行の写しは裏で
        return jr(dict(S.jobs_status(), prep=prep, state=await io(S.snapshot)))

    async def cross_catalog_counts(request):
        p = need_cross()
        b = await _body(request)
        return jr(await io(cross.catalog_counts, p, b.get("filters") or {}))

    async def cross_catalog_rows(request):
        p = need_cross()
        b = await _body(request)
        return jr(await io(cross.catalog_rows, p, b.get("filters") or {}, str(b.get("sort") or "rel"), bool(b.get("desc")), int(b.get("offset") or 0), min(int(b.get("limit") or 200), 1000)))

    async def cross_catalog_sample(request):
        p = need_cross()
        b = await _body(request)
        r = await io(cross.catalog_sample, p, b.get("filters") or {}, b.get("params") or {}, b.get("exclude_imported", True) is not False)
        r["ids"] = r["ids"][:0]               # 本数だけ返す（id の列は大きい）
        return jr(r)

    async def cross_catalog_export(request):
        p = need_cross()
        b = await _body(request)
        long = bool(b.get("long"))
        path = norm(b.get("path") or os.path.join(p.dir, "exports", f"{'merged' if long else 'catalog'}_{time.strftime('%Y%m%d_%H%M')}.csv"))
        return jr(await io(cross.export_catalog, p, path, b.get("filters") or {}, long))

    async def cross_sync_plan(request):
        p = need_cross()
        b = await _body(request)
        return jr(await io(cross.sync_plan, p, "pull" if b.get("direction") == "pull" else "push"))

    async def cross_sync(request):
        p = need_cross()
        b = await _body(request)
        S.bg.submit(CrossSyncJob("pull" if b.get("direction") == "pull" else "push", user(), bool(b.get("overwrite"))), front=True)
        return jr(S.jobs_status())

    async def cross_export_list(request):
        p = need_cross()
        b = await _body(request)
        path = norm(b.get("path") or os.path.join(p.dir, "exports", f"list_{time.strftime('%Y%m%d_%H%M')}.csv"))
        return jr(await io(cross.export_list, p, path, _filters(b.get("filters") or {})))

    async def cross_copy(request):
        p = need_cross()
        b = await _body(request)
        out = norm(b.get("out_dir") or "")
        if not out:
            raise ApiError(T("写す先のフォルダを指定してください", "Choose a folder to copy to"))
        S.bg.submit(CrossCopyJob(out, _filters(b.get("filters") or {})), front=True)
        return jr(S.jobs_status())

    async def yolo_export(request):
        p = S.need()
        b = await _body(request)
        opts = dict(out_dir=norm(b.get("out_dir") or os.path.join(p.dir, "exports", "yolo")), filters=_filters(b.get("filters") or {}),
                    per_species=b.get("per_species", True), class_mode=b.get("class_mode") or "animal0", write_images=b.get("write_images", True), in_place=bool(b.get("in_place")),
                    frames="all" if b.get("frames") == "all" else "anchor")      # 動画から書くフレーム: anchor = 学習フレームだけ（既定）/ all = 枠のあるフレームを全部
        S.bg.submit(YoloExportJob(opts), front=True)
        return jr(S.jobs_status())

    async def timelapse_preview(request):
        p = S.need()
        b = await _body(request)
        path = norm(b.get("path", ""))
        if not os.path.isfile(path):
            raise ApiError(T(f"ファイルがありません: {path}", f"The file does not exist: {path}"))
        return jr(await io(timelapse.preview, p, path))

    async def timelapse_import(request):
        p = S.need()
        b = await _body(request)
        path = norm(b.get("path", ""))
        if not os.path.isfile(path):
            raise ApiError(T(f"ファイルがありません: {path}", f"The file does not exist: {path}"))
        res = {}
        if b.get("template", True):
            tpl = await io(timelapse.read_template, path)
            res["template"] = await io(timelapse.import_template, p, tpl, b.get("mapping") or {}, bool(b.get("only_mapped")))
        if b.get("data") and tpl_has_data(path):
            res["data"] = await io(lambda: timelapse.import_data(p, path, b.get("prefix") or "", bool(b.get("as_verified")), user(), bool(b.get("overwrite_verified")), b.get("mapping") or {}))
        res["species"] = p.species.to_dict()
        res["fields"] = p.fields.to_dict()
        return jr(res)

    def tpl_has_data(path: str) -> bool:
        try:
            return timelapse.read_template(path)["has_data"]
        except Exception:
            return False

    async def merge_export(request):
        p = S.need()
        b = await _body(request)
        return jr(await io(merge_mod.export_judgements, p, b.get("path"), user(), _filters(b.get("filters") or {})))

    async def merge_import(request):
        p = S.need()
        b = await _body(request)
        path = norm(b.get("path", ""))
        if not os.path.isfile(path):
            raise ApiError(T(f"ファイルがありません: {path}", f"The file does not exist: {path}"))
        return jr(await io(merge_mod.import_judgements, p, path, user()))

    async def merge_conflicts(request):
        return jr(dict(conflicts=await io(merge_mod.list_conflicts, S.need().db)))

    async def merge_resolve(request):
        p = S.need()
        b = await _body(request)
        await io(merge_mod.resolve_conflict, p.db, int(b.get("item_id")), b.get("choice") or "mine", user())
        return jr(dict(ok=True))

    # ---- 設定など ----
    async def settings_get(request):
        return jr(S.settings.to_dict())

    async def settings_post(request):
        b = await _body(request)
        d = S.settings.update(b)
        if "ffmpeg_path" in b:
            media.reset_ffmpeg_cache()
        return jr(d)

    async def ui_post(request):
        b = await _body(request)
        S.state.ui.update(b)
        S.state.save()
        return jr(dict(ok=True))

    async def quit_(request):
        log.info(T("終了の要求", "Quit requested"))
        asyncio.get_running_loop().call_later(0.2, request.app["shutdown"].set)
        return jr(dict(ok=True))

    async def restart(request):
        """起動し直す（プログラムのファイルを入れ替えたあと）: 同じ Python で app.py をもう 1 つ起動する。新しい方が、起動時の決まり（app.py）で
        古い版のこのサーバーに終了を頼んで同じポートを引き継ぐ。画面はポーリングで build が変わったのを見て読み直す（新しい方はブラウザを開かない）"""
        import subprocess
        app_py = os.path.join(str(APP_DIR), "app.py")
        args = [sys.executable, app_py, "--no-browser"] + [a for a in sys.argv[1:] if a != "--no-browser"]
        flags = 0
        if sys.platform.startswith("win"):
            flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        try:
            subprocess.Popen(args, cwd=str(APP_DIR), close_fds=True, creationflags=flags, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except Exception as e:
            raise ApiError(T(f"起動し直せません: {e}", f"Cannot restart: {e}"))
        log.info(T("起動し直しの要求: %s", "Restart requested: %s"), " ".join(args))
        return jr(dict(ok=True, build=BUILD))

    r = app.router
    r.add_get("/", index)
    r.add_get("/api/ping", ping)
    r.add_get("/api/state", state)
    r.add_post("/api/dialog", dialog)
    r.add_post("/api/project/open", project_open)
    r.add_post("/api/project/tidy", project_tidy)
    r.add_post("/api/fs/prune_empty", fs_prune_empty)
    r.add_post("/api/export/subset_check", export_subset_check)
    r.add_get("/api/projects/recent", projects_recent)
    r.add_post("/api/export/subset", export_subset)
    r.add_post("/api/export/files", export_files)
    r.add_post("/api/fs/reveal", fs_reveal)
    r.add_post("/api/items/{id}/reveal", item_reveal)
    r.add_post("/api/projects/forget", projects_forget)
    r.add_post("/api/project/root", project_root)
    r.add_post("/api/project/close", project_close)
    r.add_post("/api/project/settings", project_settings)
    r.add_post("/api/project/pattern/preview", pattern_preview_api)
    r.add_get("/api/project/station", station_info)
    r.add_post("/api/project/station/preview", station_preview)
    r.add_post("/api/project/station/pick", station_pick)
    r.add_post("/api/project/rescan", rescan)
    r.add_get("/api/project/facets", facets)
    r.add_get("/api/items", items)
    r.add_get("/api/items/count", items_count)
    r.add_get("/api/items/ids", items_ids)
    r.add_get("/api/items/exts", items_exts)
    r.add_get("/api/items/{id}", item_detail)
    r.add_get("/api/items/{id}/index", item_index)
    r.add_get("/api/items/{id}/neighbor", item_neighbor)
    r.add_post("/api/items/{id}/save", item_save)
    r.add_post("/api/items/{id}/note", item_note)
    r.add_post("/api/items/{id}/favorite", item_favorite)
    r.add_post("/api/time/apply", time_apply)
    r.add_post("/api/items/{id}/prepare", prepare)
    r.add_get("/api/items/{id}/video", video)
    r.add_get("/api/items/{id}/thumb", thumb)
    r.add_get("/api/items/{id}/image", image)
    r.add_post("/api/undo", undo)
    r.add_post("/api/assign", assign)
    r.add_get("/api/species", species_get)
    r.add_post("/api/species", species_post)
    r.add_post("/api/species/add", species_add)
    r.add_post("/api/species/check", species_check)
    r.add_post("/api/species/import", species_import)
    r.add_post("/api/species/import/preview", species_import_preview)
    r.add_post("/api/species/template", species_template)
    r.add_get("/api/species/status", species_status)
    r.add_get("/api/species/suggest", species_suggest)
    r.add_get("/api/species/candidates", species_candidates)
    r.add_post("/api/species/add_many", species_add_many)
    r.add_post("/api/species/model", species_model)
    r.add_post("/api/species/export", species_export)
    r.add_get("/api/fields", fields_get)
    r.add_post("/api/fields", fields_post)
    r.add_get("/api/jobs", jobs)
    r.add_post("/api/jobs/meta", jobs_meta)
    r.add_post("/api/jobs/stop", jobs_stop)
    r.add_post("/api/archive/plan", archive_plan)
    r.add_post("/api/archive/start", archive_start)
    r.add_post("/api/archive/stop", archive_stop)
    r.add_post("/api/export/csv", export_csv)
    r.add_post("/api/export/index", export_index)
    r.add_post("/api/export/timelapse", export_timelapse)
    r.add_get("/api/camtrapdp/info", camtrapdp_info)
    r.add_post("/api/camtrapdp/template", camtrapdp_template)
    r.add_post("/api/camtrapdp/stations", camtrapdp_stations)
    r.add_post("/api/camtrapdp/check", camtrapdp_check)
    r.add_post("/api/export/camtrapdp", export_camtrapdp)
    r.add_post("/api/export/script", export_script)
    r.add_get("/api/yolo/preview", yolo_preview)
    r.add_post("/api/yolo/import", yolo_import)
    r.add_post("/api/yolo/export", yolo_export)
    r.add_get("/api/cross/info", cross_info)
    r.add_post("/api/cross/sources/add", cross_source_add)
    r.add_post("/api/cross/sources/remove", cross_source_remove)
    r.add_post("/api/cross/sources/labels", cross_source_labels)
    r.add_post("/api/cross/sources/add_under", cross_sources_add_under)
    r.add_get("/api/cross/labels", cross_labels)
    r.add_post("/api/cross/labels/read", cross_labels_read)
    r.add_post("/api/cross/labels/save", cross_labels_save)
    r.add_post("/api/cross/catalog/build", cross_catalog_build)
    r.add_post("/api/cross/catalog/import_from", cross_catalog_import_from)
    r.add_post("/api/cross/labels/import", cross_labels_import)
    r.add_post("/api/cross/catalog/counts", cross_catalog_counts)
    r.add_post("/api/cross/catalog/rows", cross_catalog_rows)
    r.add_post("/api/cross/catalog/sample", cross_catalog_sample)
    r.add_post("/api/cross/catalog/export", cross_catalog_export)
    r.add_post("/api/cross/report", cross_report)
    r.add_post("/api/cross/eval_batches", cross_eval_batches)
    r.add_post("/api/cross/sources/refresh", cross_sources_refresh)
    r.add_post("/api/cross/plan", cross_plan)
    r.add_post("/api/cross/import", cross_import)
    r.add_post("/api/cross/items/remove", cross_items_remove)
    r.add_post("/api/cross/imports/remove", cross_imports_remove)
    r.add_post("/api/cross/catalog/files_out", cross_catalog_files_out)
    r.add_post("/api/cross/sync/plan", cross_sync_plan)
    r.add_post("/api/cross/sync", cross_sync)
    r.add_post("/api/cross/export_list", cross_export_list)
    r.add_post("/api/cross/copy", cross_copy)
    r.add_post("/api/export/md_json", export_md_json)
    r.add_get("/api/items/{id}/stay", item_stay)
    r.add_post("/api/items/{id}/stay", item_stay_save)
    r.add_post("/api/items/{id}/area", item_area_save)
    r.add_post("/api/export/stay", export_stay)
    r.add_post("/api/detect/plan", detect_plan)
    r.add_post("/api/detect/start", detect_start)
    r.add_post("/api/detect/stop", detect_stop)
    r.add_get("/api/detect/env", detect_env)
    r.add_get("/api/detect/labels", detect_labels)
    r.add_post("/api/detect/eval", detect_eval)
    r.add_post("/api/detect/eval/csv", detect_eval_csv)
    r.add_post("/api/judge/eval_prior", judge_eval_prior)
    r.add_post("/api/judge/eval_prior/csv", judge_eval_prior_csv)
    r.add_post("/api/judge/bulk_verify", bulk_verify)
    r.add_get("/api/spot/status", spot_status)
    r.add_post("/api/spot/start", spot_start)
    r.add_post("/api/spot/finish", spot_finish)
    r.add_post("/api/spot/cancel", spot_cancel)
    r.add_get("/api/project/cache", cache_info)
    r.add_post("/api/project/cache/clear", cache_clear)
    r.add_get("/api/train/plan", train_plan)
    r.add_post("/api/train/start", train_start)
    r.add_post("/api/train/sources", train_sources)
    r.add_post("/api/train/stop", train_stop)
    r.add_get("/api/train/models", train_models)
    r.add_post("/api/train/models/delete", train_models_delete)
    r.add_post("/api/train/models/share", train_models_share)
    r.add_post("/api/train/use", train_use)
    r.add_get("/api/train/result", train_result)
    r.add_get("/api/items/{id}/detections", item_detections)
    r.add_get("/api/items/{id}/raw", raw)
    r.add_post("/api/items/bulk", items_bulk)
    r.add_post("/api/items/{id}/exclude", item_exclude)
    r.add_post("/api/items/{id}/boxes", item_boxes)
    r.add_get("/api/items/{id}/crops", item_crops)
    r.add_get("/api/items/{id}/crop/{k}", item_crop_image)
    r.add_post("/api/items/{id}/crops/exclude", item_crops_exclude)
    r.add_post("/api/items/{id}/crops/anchor", item_crops_anchor)
    r.add_post("/api/import/csv/preview", import_preview)
    r.add_post("/api/import/csv/values", import_values)
    r.add_post("/api/import/csv", import_csv)
    r.add_post("/api/import/timelapse/preview", timelapse_preview)
    r.add_post("/api/import/timelapse", timelapse_import)
    r.add_post("/api/merge/export", merge_export)
    r.add_post("/api/merge/import", merge_import)
    r.add_get("/api/merge/conflicts", merge_conflicts)
    r.add_post("/api/merge/resolve", merge_resolve)
    r.add_get("/api/settings", settings_get)
    r.add_post("/api/settings", settings_post)
    r.add_post("/api/ui", ui_post)
    r.add_post("/api/quit", quit_)
    r.add_post("/api/restart", restart)
    from . import search as search_mod; search_mod.register(app, S, io)      # 高度な検索（別窓 /search と /api/search/…）
    r.add_static("/static/", STATIC_DIR, show_index=False)
    return app


async def serve(session: Session, host: str, port: int, on_ready=None) -> None:
    app = make_app(session)
    runner = web.AppRunner(app, access_log=None, max_line_size=262144)      # 高度な検索の条件（adv の JSON）が一覧の URL に入るので、URL の長さの上限を上げる（既定は 8190 バイト）
    await runner.setup()
    site = web.TCPSite(runner, host, port)
    await site.start()
    log.info(T("サーバー: http://%s:%d/", "TrapNote is running at http://%s:%d/"), host, port)
    if on_ready:
        on_ready(port)
    await app["shutdown"].wait()
    await asyncio.sleep(0.3)
    session.close()
    await runner.cleanup()
    log.info(T("終了しました", "TrapNote has quit"))
