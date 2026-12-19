"""裏の処理（ジョブ）。レーンごとに 1 つのスレッドが順に処理する。
  bg レーン: 走査、メタデータの取得
  transcode レーン: 次に見る動画の先の変換（prefetch）
  archive レーン: 保存用の変換
  ml レーン: 検出と種判別（第 2 段階。GPU を使うので 1 本ずつ）
進捗はメモリと jobs 表に持ち、途中で止めても次回は未処理のものから再開できる（対象ごとの状態 meta_state などが DB にあるため）"""
from __future__ import annotations

import logging
import os
import shutil
import threading
import time
import traceback
from collections import deque
from concurrent.futures import ThreadPoolExecutor

from .paths import background_thread, foreground_active

from . import media
from .db import now_iso
from .lang import T

log = logging.getLogger(__name__)


class Job:
    def __init__(self, kind: str, params: dict | None = None, label: str = ""):
        self.kind = kind
        self.params = params or {}
        self.label = label or kind
        self.id: int | None = None
        self.state = "queued"          # queued | running | done | stopped | failed
        self.total = 0
        self.done = 0
        self.failed = 0
        self.skipped = 0
        self.message = ""
        self.current = ""
        self.started = 0.0
        self.finished = 0.0
        self.stop_flag = threading.Event()
        self.error: str | None = None

    def status(self) -> dict:
        el = (self.finished or time.time()) - self.started if self.started else 0.0
        rate = self.done / el if el > 0 and self.done else 0.0
        remain = (self.total - self.done - self.skipped) / rate if rate > 0 else None
        return dict(id=self.id, kind=self.kind, label=self.label, state=self.state, total=self.total, done=self.done,
                    failed=self.failed, skipped=self.skipped, message=self.message, current=self.current,
                    elapsed=round(el, 1), remain=round(remain, 1) if remain is not None else None, error=self.error)

    def run(self, ctx) -> None:        # 継承して書く
        raise NotImplementedError


class Lane:
    def __init__(self, name: str, ctx):
        self.name = name
        self.ctx = ctx
        self.queue: deque[Job] = deque()
        self.current: Job | None = None
        self.history: deque[Job] = deque(maxlen=20)
        self.cv = threading.Condition()
        self.thread = threading.Thread(target=self._loop, name=f"lane-{name}", daemon=True)
        self.closing = False
        self.thread.start()

    _seq = 0

    def submit(self, job: Job, front: bool = False) -> Job:
        db = self.ctx.db()
        if db is not None:
            try:
                job.id = db.job_create(job.kind, job.params)
            except Exception as e:
                log.warning(T("ジョブを記録できません: %s", "Could not record the job: %s"), e)
        if job.id is None:                            # プロジェクトが開いていないときも id を持つ（画面が「入れた処理が終わった」を id で見るため。負の数で DB の id と区別）
            Lane._seq += 1
            job.id = -Lane._seq
        with self.cv:
            (self.queue.appendleft if front else self.queue.append)(job)
            self.cv.notify()
        return job

    def _loop(self) -> None:
        while not self.closing:
            with self.cv:
                while not self.queue and not self.closing:
                    self.cv.wait(1.0)
                if self.closing:
                    return
                job = self.queue.popleft()
                self.current = job
            job.state, job.started = "running", time.time()
            self._record(job, state="running", started_at=now_iso())
            try:
                job.run(self.ctx)
                job.state = "stopped" if job.stop_flag.is_set() else "done"
            except Exception as e:
                job.state, job.error = "failed", f"{type(e).__name__}: {e}"
                log.error(T("ジョブ %s の失敗: %s\n%s", "Job %s failed: %s\n%s"), job.label, e, traceback.format_exc())
            job.finished = time.time()
            self._record(job, state=job.state, total=job.total, done=job.done, failed=job.failed, skipped=job.skipped,
                         message=(job.error or job.message)[:500], finished_at=now_iso())
            with self.cv:
                self.current = None
                self.history.appendleft(job)

    def _record(self, job: Job, **kw) -> None:
        db = self.ctx.db()
        if db is None or job.id is None or job.id < 0:
            return
        try:
            db.job_update(job.id, **kw)
        except Exception as e:
            log.debug(T("ジョブの記録の失敗: %s", "Could not record the job: %s"), e)

    def yield_current(self, kinds) -> bool:
        """いま実行中の処理が kinds（"meta" など、あとでやり直せるもの）なら止めて、次の処理に順番を譲る。止めたら True（呼ぶ側が同じ処理を列の最後に入れ直す）"""
        with self.cv:
            j = self.current
            if j is not None and j.kind in kinds and not j.stop_flag.is_set():
                j.stop_flag.set()
                j.message = T("別の処理に順番を譲りました（あとで続きをします）", "Gave way to another task (it will continue later)")
                return True
        return False

    def stop_all(self) -> None:
        with self.cv:
            for j in self.queue:
                j.state = "stopped"
                j.stop_flag.set()
            self.queue.clear()
            if self.current:
                self.current.stop_flag.set()

    def status(self) -> dict:
        with self.cv:
            return dict(current=self.current.status() if self.current else None,
                        queued=[j.status() for j in self.queue], recent=[j.status() for j in list(self.history)[:5]])

    def close(self) -> None:
        self.closing = True
        self.stop_all()
        with self.cv:
            self.cv.notify_all()


# ---------- 具体的なジョブ ----------
def apply_meta(c, iid: int, m: dict | None, err: str | None) -> None:
    """ffprobe の結果 m（media.probe）を items に書く（失敗なら meta_state=2）。CSV 由来の日時は残す。時刻の修正のずれは保つ"""
    if m is None:
        c.execute("UPDATE items SET meta_state=2, meta_error=?, updated_at=? WHERE id=?", (err, now_iso(), iid))
        return
    off = c.execute("SELECT time_offset_sec, datetime_source, datetime FROM items WHERE id=?", (iid,)).fetchone()
    c.execute("UPDATE items SET duration=?, width=?, height=?, fps=?, n_frames=?, vcodec=?, acodec=?, container=?, "
              "datetime=COALESCE(CASE WHEN datetime_source='csv' THEN datetime END, ?), "
              "datetime_source=CASE WHEN datetime_source='csv' THEN 'csv' ELSE ? END, "
              "meta_state=1, meta_error=NULL, updated_at=? WHERE id=?",
              (m["duration"], m["width"], m["height"], m["fps"], m["n_frames"], m["vcodec"], m["acodec"], m["container"],
               m["datetime"], m["datetime_source"], now_iso(), iid))
    if off and off[0] is not None:       # 修正のずれを保ったまま修正後を計算し直す
        base = off[2] if off[1] == "csv" else m["datetime"]
        c.execute("UPDATE items SET datetime_corrected=? WHERE id=?", (media.shift_dt(base, off[0]), iid))


def ensure_meta(project, item_id: int, ffmpeg_path: str = "") -> dict | None:
    """対象のメタデータがまだなら、その場で ffprobe して書く（横断プロジェクトは取り込んだ全動画のメタデータを前もって取らず、開いたとき・検出するときに 1 本ずつ取る）。
    返り値は items の行（dict）か None"""
    db = project.db
    r = db.q1("SELECT id, rel_path, kind, meta_state, missing FROM items WHERE id=?", (item_id,))
    if r is None:
        return None
    if r["meta_state"] == 1 or r["kind"] != "video" or r["missing"]:
        return dict(r)
    src = project.abs_path(r["rel_path"])
    if not os.path.isfile(src):
        return dict(r)
    ffmpeg, ffprobe = media.find_ffmpeg(ffmpeg_path)
    try:
        m, err = media.probe(src, ffmpeg, ffprobe, bool(project.setting("z_is_utc")), background=True), None
    except Exception as e:
        m, err = None, f"{type(e).__name__}: {e}"
    with db.tx() as c:
        apply_meta(c, item_id, m, err)
    return dict(db.q1("SELECT id, rel_path, kind, meta_state, missing, duration, fps FROM items WHERE id=?", (item_id,)))


class MetaJob(Job):
    """メタデータ（長さ、解像度、fps、日時）を未取得の対象について取る。ffprobe は別プロセスなので並列にする。
    動画はまずヘッダを直接読む（fastprobe。プロセスを起こさないので桁違いに速い）。知らないカメラの形式で違う値を黙って書かないように、
    署名（ファイルの「型」）ごとに最初の 2 本と、そのあと SPOT 本ごとに 1 本を ffprobe と突き合わせ、違えばその署名の動画を、この処理で既に書いた分も含めて ffprobe で取り直す。
    ヘッダからは言い切れない動画（fastprobe が None）と画像は今までどおり。環境変数 TRAPNOTE_FAST_PROBE=0 なら、全部を今までどおり ffprobe で取る。
    ffprobe がない PC（imageio-ffmpeg には ffmpeg しか入っていない。インストーラで入れた環境はこれ）でも、速い経路を使う（確認事項 148 回目。
    前は ffprobe があるときだけで、ないと全部を `ffmpeg -i` で 1 本ずつ取っていた: 5,201 件で 2 分 50 秒）。そのときの突き合わせの相手は `ffmpeg -i` の表示から
    読んだ値で、表示が丸めてあるぶん（長さ 0.01 秒、fps 小数 2 桁）だけを許して比べる（fastprobe.differences の loose）。合っていれば、突き合わせた動画にも
    ヘッダから読んだ値（丸めていない値）を書く（同じプロジェクトの中で、丸めた値と丸めていない値が混ざらないように）"""

    CHUNK = 200          # 速い経路で一度に進める本数（「止める」と進捗の表示はこの単位）
    SPOT = 500           # 信用した署名でも、この本数ごとに 1 本を ffprobe と突き合わせる
    FAST_WORKERS = 8     # ヘッダを読むスレッドの数（まだ読んでいない HDD では 8 本同時がいちばん速い: 1 本 8 ms → 4 ms。SSD では CPU の 1 核ぶんで頭打ち）
    FAST_LOW_IO = False  # True: ヘッダを読むスレッドのディスクの優先度を「とても低い」にする（ffprobe と同じ扱い）。HDD では同時に読めなくなり約 1.8 倍かかるので、
    #                      既定は通常の優先度（読むのは 1 本あたり 8〜64 KB で、全体でも数十秒で終わる）

    def __init__(self, item_ids: list[int] | None = None, workers: int = 4):
        super().__init__("meta", dict(n=len(item_ids) if item_ids else None), T("メタデータの取得", "Reading metadata"))
        self.item_ids = item_ids
        self.workers = workers

    def run(self, ctx) -> None:
        project = ctx.project
        if project is None:
            return
        db = project.db
        ffmpeg, ffprobe = media.find_ffmpeg(ctx.settings.get("ffmpeg_path", ""))
        z = bool(project.setting("z_is_utc"))
        if self.item_ids:
            qs = ",".join("?" * len(self.item_ids))
            rows = db.q(f"SELECT id, rel_path, kind FROM items WHERE id IN ({qs}) AND missing=0", tuple(self.item_ids))
        else:
            rows = db.q("SELECT id, rel_path, kind FROM items WHERE meta_state=0 AND missing=0 ORDER BY id")
        self.total = len(rows)
        pending = []
        last_flush = time.time()

        def one(r):
            p = project.abs_path(r["rel_path"])
            try:
                m = media.probe(p, ffmpeg, ffprobe, z, background=True)
                return (r["id"], m, None)
            except Exception as e:
                return (r["id"], None, f"{type(e).__name__}: {e}")

        def flush():
            nonlocal pending
            if not pending:
                return
            with db.tx() as c:
                for iid, m, err in pending:
                    apply_meta(c, iid, m, err)
            pending = []

        step = max(1, self.workers) * 4                      # ex.map は全部を先に投げてしまい「止める」が効かないので、少しずつ投げる

        def run_fast(ex):
            """速い経路。ex は ffprobe 用のスレッド（今までと同じ本数）"""
            from . import fastprobe
            from .paths import kind_of
            trust: dict = {}        # 署名 → ffprobe と一致した本数（2 本で信用する）
            since: dict = {}        # 署名 → 最後に突き合わせてから、速い経路の値をそのまま使った本数
            wrote: dict = {}        # 署名 → 速い経路の値をそのまま書いた行（rows の番号）。あとで違いが出たら取り直す
            bad: set = set()        # ffprobe と違う値が出た署名（以後は ffprobe で取る）
            n_fast = n_slow = 0
            loose = not ffprobe     # ffprobe がない: 突き合わせの相手は `ffmpeg -i` の表示（丸めた値）。丸めのぶんだけを許して比べる

            def fast_one(r):
                p = project.abs_path(r["rel_path"])
                return None if kind_of(p) == "image" else fastprobe.probe_fast(p, z)

            def slow(idx):
                """rows の番号の並びを今までどおり（media.probe）で取る。「止める」が来たら済んだところまで。返り値 {番号: 値（失敗は None）}"""
                got = {}
                for j0 in range(0, len(idx), step):
                    if self.stop_flag.is_set():
                        break
                    part = idx[j0:j0 + step]
                    for i, (iid, m, err) in zip(part, ex.map(one, [rows[i] for i in part])):
                        got[i] = m
                        pending.append((iid, m, err))
                        if err:
                            self.failed += 1
                        else:
                            self.done += 1
                return got

            with ThreadPoolExecutor(max(1, self.FAST_WORKERS), thread_name_prefix="metafast", initializer=fastprobe.low_io_thread if self.FAST_LOW_IO else None) as fx:
                for i0 in range(0, len(rows), max(1, self.CHUNK)):
                    if self.stop_flag.is_set():
                        break
                    idx = list(range(i0, min(i0 + max(1, self.CHUNK), len(rows))))
                    self.current = rows[i0]["rel_path"]
                    fast = dict(zip(idx, fx.map(fast_one, [rows[i] for i in idx])))
                    # 先に ffprobe にかけるもの: 言い切れないもの・画像、違いが出た署名のもの、まだ信用していない署名の最初の 2 本、信用した署名の SPOT 本ごとの 1 本
                    first, check, plan = [], {}, {}
                    for i in idx:
                        f = fast[i]
                        sig = f["sig"] if f else None
                        if f is None or sig in bad:
                            first.append(i)
                        elif trust.get(sig, 0) + plan.get(sig, 0) < 2:
                            plan[sig] = plan.get(sig, 0) + 1
                            check[i] = sig
                            first.append(i)
                        elif since.get(sig, 0) + 1 >= self.SPOT:
                            since[sig] = 0
                            check[i] = sig
                            first.append(i)
                        else:
                            since[sig] = since.get(sig, 0) + 1
                    got = slow(first)
                    n_slow += len(got)
                    redo = []
                    for i, sig in check.items():
                        m = got.get(i)
                        if m is None:                        # 止めた、または ffprobe の失敗: 突き合わせられなかった
                            continue
                        diff = fastprobe.differences(fast[i], m, loose=loose)
                        if not diff:
                            trust[sig] = trust.get(sig, 0) + 1
                            if loose:                        # 相手は丸めた値。合っていたので、この動画にもヘッダから読んだ値（丸めていない）を書く
                                for n0, (iid0, m0, _e) in enumerate(pending):
                                    if m0 is m:
                                        pending[n0] = (iid0, fast[i], None)
                                        break
                        elif sig not in bad:
                            bad.add(sig)
                            redo += wrote.pop(sig, [])
                            log.warning(T("メタデータ: ヘッダから読んだ値が ffprobe と違うので、この型の動画は ffprobe で取ります（違った項目: %s）。例 %s: %s、型 %s", "Metadata: the values read from the header differ from ffprobe, so videos of this type are read with ffprobe (fields that differ: %s). Example %s: %s, type %s"),
                                        T("、", ", ").join(diff), rows[i]["rel_path"], {k: (fast[i][k], m[k]) for k in diff}, sig)
                    if redo:                                 # 既に書いた分は「未取得」に戻してから取り直す（途中で止まっても、次の回に取り直される）
                        with db.tx() as c:
                            c.executemany("UPDATE items SET meta_state=0 WHERE id=?", [(rows[i]["id"],) for i in redo])
                        self.done -= len(redo)
                        n_fast -= len(redo)
                    done_first = set(first)
                    rest = []
                    for i in idx:
                        if i in done_first:
                            continue
                        sig = fast[i]["sig"]
                        if sig in bad or trust.get(sig, 0) < 2:
                            rest.append(i)
                        else:
                            pending.append((rows[i]["id"], fast[i], None))
                            wrote.setdefault(sig, []).append(i)
                            self.done += 1
                            n_fast += 1
                    n_slow += len(slow(redo + rest))
                    flush()
            log.info(T("メタデータ: ヘッダから %d 件、ffprobe など今までの方法で %d 件（型 %d 種、うち ffprobe に回した型 %d 種。突き合わせの相手: %s）", "Metadata: %d read from the header, %d with ffprobe or the earlier methods (%d types, of which %d were handed to ffprobe; checked against: %s)"),
                     n_fast, n_slow, len(trust) + len(bad - set(trust)), len(bad), T("ffmpeg -i の表示", "the output of ffmpeg -i") if loose else "ffprobe")

        with ThreadPoolExecutor(max(1, self.workers), thread_name_prefix="meta") as ex:
            if (ffprobe or ffmpeg) and os.environ.get("TRAPNOTE_FAST_PROBE", "1").strip() != "0":
                run_fast(ex)
            else:
                for i0 in range(0, len(rows), step):
                    if self.stop_flag.is_set():
                        break
                    for iid, m, err in ex.map(one, rows[i0:i0 + step]):
                        pending.append((iid, m, err))
                        if err:
                            self.failed += 1
                        else:
                            self.done += 1
                        self.current = rows[i0]["rel_path"] if i0 < len(rows) else ""
                    if len(pending) >= 50 or time.time() - last_flush > 2.0:
                        flush()
                        last_flush = time.time()
        flush()
        self.message = T(f"{self.done} 件取得、{self.failed} 件失敗", f"{self.done} read, {self.failed} failed")


class SpeciesModelJob(Job):
    """SpeciesNet のモデルを取ってきて読み込む（確認事項 149 回目）。まだ取ってきていない PC で、種リストの窓の「候補から選ぶ」
    （SpeciesNet が知っている種の一覧。モデルと一緒に置かれるファイルを読む）を使えるようにするためのもの。自動判定をはじめて流すときと同じ取り方"""

    def __init__(self):
        super().__init__("species_model", {}, T("SpeciesNet のモデルの準備", "Preparing the SpeciesNet model"))

    def run(self, ctx) -> None:
        from . import detect
        project = ctx.project
        if project is None:
            return
        self.total = 1
        hub = ctx.model_hub()
        s = detect.project_settings(project)

        def prog(msg: str = "") -> None:
            self.current = str(msg or "")
        hub.load_classifier(s.get("speciesnet_model") or detect.SPECIESNET_DEFAULT, prog, self.stop_flag.is_set)
        self.done = 1
        self.message = T("SpeciesNet のモデルを読み込みました", "The SpeciesNet model is loaded")


class NoSpace(RuntimeError):
    """ドライブの空きが足りない（保存用の変換を、失敗を重ねずに、そこで止める。文の言語によらずに見分けるための型）"""


class TranscodeJob(Job):
    """再生用 MP4 を先に作っておく（prefetch）。既にあるものは飛ばす"""

    def __init__(self, item_ids: list[int], label: str = ""):
        super().__init__("transcode", dict(n=len(item_ids)), label or T("再生用の変換", "Playback conversion"))
        self.item_ids = item_ids

    def run(self, ctx) -> None:
        self.total = len(self.item_ids)
        for iid in self.item_ids:
            if self.stop_flag.is_set():
                break
            try:
                r = ctx.ensure_playable(iid, wait=True)
                if r.get("made"):
                    self.done += 1
                else:
                    self.skipped += 1
            except Exception as e:
                self.failed += 1
                log.warning(T("変換の失敗 %s: %s", "Conversion failed %s: %s"), iid, e)


class ArchiveJob(Job):
    """保存用の変換: AVI など（ブラウザで直接再生できない動画）を H.264 の MP4 に変換し、検算に通れば一覧のパスを付け替える。
    元のファイルは設定により 残す / 別のフォルダへ移す / 消す。途中で止めても、済んだものは飛ばして再開できる"""

    def __init__(self, item_ids: list[int] | None, options: dict):
        super().__init__("archive", dict(n=len(item_ids) if item_ids else None, **options), T("保存用の変換", "Archive conversion"))
        self.item_ids = item_ids
        self.options = options
        self.orig_bytes = 0
        self.new_bytes = 0
        self.encoder = ""

    def run(self, ctx) -> None:
        import shutil
        from .paths import rel_key, abs_of
        project = ctx.project
        if project is None:
            return
        db = project.db
        ffmpeg, ffprobe = media.find_ffmpeg(ctx.settings.get("ffmpeg_path", ""))
        if not ffmpeg:
            raise RuntimeError(T("ffmpeg がありません（設定で場所を指定してください）", "ffmpeg was not found (set its location in Settings)"))
        opt = self.options
        codec = opt.get("codec") or "auto"
        use_nvenc = codec in ("auto", "nvenc") and media.has_nvenc(ffmpeg)
        if codec == "nvenc" and not use_nvenc:
            raise RuntimeError(T("NVENC（GPU の H.264 エンコーダ）が使えません。codec を auto か cpu にしてください", "NVENC (the H.264 encoder of the GPU) is not available. Set the codec to auto or cpu"))
        self.encoder = "nvenc" if use_nvenc else "libx264"
        crf = int(opt.get("crf") or 19)
        original = opt.get("original") or "keep"
        move_to = opt.get("move_to") or ""
        if original == "move" and not move_to:
            raise RuntimeError(T("移し先のフォルダが指定されていません", "No destination folder is given"))
        z = bool(project.setting("z_is_utc"))
        rows = ctx.archive_targets(self.item_ids)
        self.total = len(rows)
        for r in rows:
            if self.stop_flag.is_set():
                break
            iid, rel = r["id"], r["rel_path"]
            self.current = rel
            src = project.abs_path(rel)
            try:
                if not os.path.isfile(src):
                    raise FileNotFoundError(T("元のファイルがありません", "The original file does not exist"))
                stem, ext = os.path.splitext(src)
                dst = stem + (".MP4" if ext.isupper() else ".mp4")
                if os.path.isfile(dst):
                    raise FileExistsError(T("同じ名前の MP4 が既にあります", "An MP4 with the same name already exists"))
                st = os.stat(src)
                free = shutil.disk_usage(os.path.dirname(dst)).free
                if free < st.st_size + 512 * 1024 * 1024:           # 変換後のファイルを置く余地がない（元のサイズ + 512 MB）: 失敗を重ねずに止める
                    raise NoSpace(T(f"ドライブの空きが足りません（空き {free / 1e9:.1f} GB）。不要なファイルやキャッシュ（設定 → キャッシュ）を消してからやり直してください", f"Not enough free space on the drive ({free / 1e9:.1f} GB free). Delete unneeded files or caches (Settings → Cache) and try again"))
                t0 = time.time()
                enc = media.archive_encode(ffmpeg, src, dst, use_nvenc, crf, r["datetime"])
                m = media.probe(dst, ffmpeg, ffprobe, z)
                od, nd = r["duration"], m.get("duration")
                if not m.get("width") or (od and nd and abs(od - nd) > max(0.5, 0.02 * od)):
                    os.remove(dst)
                    raise RuntimeError(T(f"検算に通りません（長さ {od} → {nd}）", f"The converted file did not pass the check (duration {od} → {nd})"))
                os.utime(dst, (st.st_atime, st.st_mtime))       # 更新時刻（AVI の撮影日時の代わり）を引き継ぐ
                nst = os.stat(dst)
                new_rel = os.path.splitext(rel)[0] + os.path.splitext(dst)[1]
                with db.tx() as c:
                    c.execute("UPDATE items SET rel_path=?, rel_key=?, name=?, size=?, mtime=?, container=?, vcodec=?, acodec=?, width=?, height=?, fps=?, n_frames=?, "
                              "duration=COALESCE(?, duration), datetime=COALESCE(datetime, ?), datetime_source=COALESCE(datetime_source, ?), meta_state=1, "
                              "orig_rel_path=COALESCE(orig_rel_path, ?), orig_size=COALESCE(orig_size, ?), archived_at=?, updated_at=? WHERE id=?",
                              (new_rel, rel_key(new_rel), os.path.basename(new_rel), nst.st_size, nst.st_mtime, m["container"], m["vcodec"], m["acodec"],
                               m["width"], m["height"], m["fps"], m["n_frames"], nd, m["datetime"], m["datetime_source"], rel, st.st_size, now_iso(), now_iso(), iid))
                if original == "delete":
                    os.remove(src)
                elif original == "move":
                    dst2 = os.path.join(move_to, rel.replace("/", os.sep))
                    os.makedirs(os.path.dirname(dst2), exist_ok=True)
                    shutil.move(src, dst2)
                self.orig_bytes += st.st_size
                self.new_bytes += nst.st_size
                self.done += 1
                log.info(T("保存用に変換 %.1f 秒 %s（%s、%.1f MB → %.1f MB）", "Archive conversion: %.1f s %s (%s, %.1f MB → %.1f MB)"), time.time() - t0, rel, enc, st.st_size / 1e6, nst.st_size / 1e6)
            except Exception as e:
                if isinstance(e, NoSpace):
                    self.error = str(e)
                    self.message = str(e)
                    break
                self.failed += 1
                log.warning(T("保存用の変換の失敗 %s: %s", "Archive conversion failed %s: %s"), rel, e)
                db.x("UPDATE items SET meta_error=? WHERE id=?", (f"archive: {e}", iid))
            self.message = self._summary()
        self.message = self._summary()

    def _summary(self) -> str:
        return (T(f"{self.done} 本変換（{self.encoder}）、{self.failed} 本失敗。{self.orig_bytes / 1e9:.2f} GB → {self.new_bytes / 1e9:.2f} GB", f"{self.done} converted ({self.encoder}), {self.failed} failed. {self.orig_bytes / 1e9:.2f} GB → {self.new_bytes / 1e9:.2f} GB")
                + (T(f"（{100 * self.new_bytes / self.orig_bytes:.0f}%）", f" ({100 * self.new_bytes / self.orig_bytes:.0f}%)") if self.orig_bytes else ""))

    def status(self) -> dict:
        d = super().status()
        d.update(orig_bytes=self.orig_bytes, new_bytes=self.new_bytes, encoder=self.encoder)
        return d


class DetectJob(Job):
    """第 2 段階: MegaDetector で検出し、SpeciesNet で種を判別する（ml レーン）。
    対象は det_state=0（未）のもの（やり直しなら全部）。確認済みは設定により飛ばす。途中で止めても次回は残りから"""

    def __init__(self, item_ids: list[int] | None, options: dict):
        super().__init__("detect", dict(n=len(item_ids) if item_ids else None, **options), T("検出と種判別", "Detect and classify"))
        self.item_ids = item_ids
        self.options = options
        self.counts = dict(animal=0, person=0, vehicle=0, empty=0, low=0)
        self.phase = ""
        self.dl_done = 0
        self.dl_total = 0

    def run(self, ctx) -> None:
        from . import detect
        project = ctx.project
        if project is None:
            return
        db = project.db
        opt = self.options
        hub = ctx.model_hub()
        hub.apply_load()                               # PC への負荷の設定（使うコアの数など。sysload.py）
        s = detect.project_settings(project)
        classify = (opt.get("classifier") or s.get("classifier") or "speciesnet") != "none"
        # 対象
        where = ["missing=0", "meta_state<>2"]
        params: list = []
        if self.item_ids:
            where.append(f"id IN ({','.join('?' * len(self.item_ids))})")
            params += list(self.item_ids)
        use_existing = bool(opt.get("use_existing"))
        if not opt.get("redo"):
            where.append("cls_state=0" if use_existing else "det_state=0")     # 既存の枠を使うとき: 種判別がまだのもの（編集した枠など）だけ。やり直しなら全部
        if s.get("detect_skip_verified", True) and not opt.get("include_verified") and not use_existing:
            where.append("status<>'verified'")
        rows = db.q(f"SELECT id, rel_path, kind, duration, fps, det_json, meta_state FROM items WHERE {' AND '.join(where)} ORDER BY station, id", tuple(params))
        self.total = len(rows)
        if not rows:
            self.message = T("対象がありません", "Nothing to process")
            return
        ffmpeg_path = ctx.settings.get("ffmpeg_path", "")
        # モデル
        def prog(done, total):
            self.dl_done, self.dl_total = done, total
            self.current = T(f"モデルを取得中 {done / 1e6:.0f} / {total / 1e6:.0f} MB", f"Downloading the model: {done / 1e6:.0f} / {total / 1e6:.0f} MB") if total else T(f"モデルを取得中 {done / 1e6:.0f} MB", f"Downloading the model: {done / 1e6:.0f} MB")
        self.phase = "load"
        self.current = T("モデルを読み込み中", "Loading the models")
        try:
            if not use_existing:                       # 既存の枠を使うときは検出器は要らない（枠のない対象があれば process_item が読む）
                hub.load_detector(opt.get("md_model") or s.get("md_model") or "auto", prog, self.stop_flag.is_set)
            if classify:
                base = opt.get("speciesnet_model") or s.get("speciesnet_model")
                hub.load_classifier(base, prog, self.stop_flag.is_set)
                hub.set_local(project, opt.get("classifier") or s.get("classifier") or "speciesnet", base)     # 追加学習のモデル（local:<名前>）
        except ModuleNotFoundError as e:
            raise RuntimeError(T(f"Python のモジュール {e.name} がありません。インストール.bat をもう一度実行してください"
                               f"（または Anaconda Prompt で conda activate trapnote → pip install {e.name}）", f"The Python module {e.name} is not installed. Install TrapNote again, or run this in its Python environment: pip install {e.name}")) from e
        self.phase = "run"
        self.message = T(f"{hub.device_name}（{detect.frame_interval(s, hub.device)} 秒ごと）", f"{hub.device_name} (every {detect.frame_interval(s, hub.device)} s)")
        t_start = time.time()
        # 次の対象のフレームは、いまの対象をモデルに通している間に別スレッドで読んでおく（CPU の読み出しと GPU の推論を重ねる）
        # 動画の読み出しは、人が画面で動画やサムネイルを見ている間だけ、ディスクの優先度を「とても低い」に下げる（再生の読み出しを先に通す）。
        # いつも下げると、読み出しが 1 割ほど遅くなる（確認事項 133 回目に測った: 1 フレーム 14.8 → 16.5 ミリ秒）ので、見ていない間は、ふつうの優先度で読む
        reader = ThreadPoolExecutor(1, thread_name_prefix="frames")
        nxt = None

        def prefetch(row):
            background_thread(foreground_active())           # 動画 1 本ごとに決め直す
            times = None
            if use_existing:
                ex = detect.existing_boxes(db, row["id"])
                if ex:
                    times = detect.crop_times(ex, s)        # 種判別に入れる枠のフレームだけ
                elif detect.detected_without_boxes(db, row["id"]):
                    return None                             # 検出済みで枠がない対象は、そのままにする（process_item がすぐ返すので、フレームは読まない）
            item = dict(row)
            if row["kind"] == "video" and row["meta_state"] != 1:          # メタデータがまだ（横断で取り込んだ動画など）なら、ここで取る（長さが分からないとフレームを選べない）
                got = ensure_meta(project, row["id"], ffmpeg_path)
                if got:
                    item.update(duration=got.get("duration"), fps=got.get("fps"))
            return detect.load_frames(project, item, hub.device, times)
        for k, r in enumerate(rows):
            if self.stop_flag.is_set():
                break
            self.current = r["rel_path"]
            fut, nxt = nxt, (reader.submit(prefetch, rows[k + 1]) if k + 1 < len(rows) else None)
            try:
                frames = fut.result() if fut is not None else None
                res = detect.process_item(project, hub, dict(r), classify, frames, use_existing)
                self.done += 1
                sp = [x["species"] for x in res.get("results", [])]
                if res.get("flag") == "low":
                    self.counts["low"] += 1
                elif "empty" in sp:
                    self.counts["empty"] += 1
                else:
                    if res.get("animal"):
                        self.counts["animal"] += 1
                    if res.get("person"):
                        self.counts["person"] += 1
                    if res.get("vehicle"):
                        self.counts["vehicle"] += 1
            except Exception as e:
                self.failed += 1
                log.warning(T("検出の失敗 %s: %s", "Detection failed %s: %s"), r["rel_path"], e)
                db.x("UPDATE items SET det_state=2, meta_error=?, updated_at=? WHERE id=?", (f"detect: {e}", now_iso(), r["id"]))
            self.message = self._summary(time.time() - t_start)
        reader.shutdown(wait=False, cancel_futures=True)
        self.message = self._summary(time.time() - t_start)

    def _summary(self, el: float) -> str:
        c = self.counts
        per = T(f"{el / self.done:.1f} 秒/本", f"{el / self.done:.1f} s per item") if self.done else ""
        return T(f"{self.done} 本（動物 {c['animal']}、人 {c['person']}、車 {c['vehicle']}、なし {c['empty']}、要確認 {c['low']}）、{self.failed} 本失敗 {per}", f"{self.done} items (animal {c['animal']}, person {c['person']}, vehicle {c['vehicle']}, empty {c['empty']}, to check {c['low']}), {self.failed} failed {per}")

    def status(self) -> dict:
        d = super().status()
        d.update(counts=self.counts, phase=self.phase, dl_done=self.dl_done, dl_total=self.dl_total)
        return d


class TrainJob(Job):
    """第 3 段階: 追加学習（ml レーン）。方式 A は特徴量から（CPU で可）、方式 B は本体の再学習（SpeciesNet を読み込む）"""

    def __init__(self, options: dict, name: str):
        super().__init__("train", dict(kind=options.get("kind", "A"), name=name, init_from=options.get("init_from"), sources=options.get("sources") or []), T("追加学習", "Retraining"))
        self.options = options
        self.name = name
        self.phase = ""
        self.result: dict | None = None

    def run(self, ctx) -> None:
        from . import detect, train
        project = ctx.project
        if project is None:
            return
        opts = train.train_settings(project, self.options)
        opts["holdout_stations"] = self.options.get("holdout_stations") or None
        opts["holdout_batches"] = [str(x) for x in (self.options.get("holdout_batches") or []) if str(x)]      # 検証用の組（gold など）
        kind = self.options.get("kind", "A")
        sources = [str(x) for x in (self.options.get("sources") or [])] or None      # 材料に加えるほかのプロジェクト

        def prog(phase, a, b, msg):
            self.phase = phase
            self.done, self.total = int(a), int(b)
            self.current = msg or ""
        self.phase = "collect"
        if kind == "B":
            hub = ctx.model_hub()
            hub.apply_load()                           # PC への負荷の設定（使うコアの数。sysload.py）。学習のバッチ（train_batch_b）は変えない
            s = detect.project_settings(project)
            self.current = T("モデルを読み込み中", "Loading the models")
            hub.load_classifier(s.get("speciesnet_model"), None, self.stop_flag.is_set)
            init = self.options.get("init_from") or None
            hub.set_local(project, f"local:{init}" if init else "speciesnet", s.get("speciesnet_model"))        # 元の重み（または出発点のモデル）で学習する
            self.result = train.run_train_b(project, hub, opts, self.name, prog, self.stop_flag.is_set, init_from=init, sources=sources)
        else:
            self.result = train.run_train_a(project, opts, self.name, prog, self.stop_flag.is_set, sources=sources)
        r = self.result
        ev = r.get("eval")
        if ev and ev["before"]["n"]:
            b, a = ev["before"], ev["after"]
            who = T(f"組 {', '.join(ev['batches'])}", f"batch {', '.join(ev['batches'])}") if ev.get("batches") else T("地点", "held-out stations")
            self.message = T(f"{self.name}: 検証用（{who}）{ev['n_items']} 本の一致率 {100 * b['exact'] / b['n']:.0f}% → {100 * a['exact'] / a['n']:.0f}%（学習 {r['n_items']} 本・{r['n_crops']} 枠・{len(r['classes'])} 種）", f"{self.name}: agreement on the {ev['n_items']} validation videos ({who}) {100 * b['exact'] / b['n']:.0f}% → {100 * a['exact'] / a['n']:.0f}% (trained on {r['n_items']} videos, {r['n_crops']} crops, {len(r['classes'])} species)")
        else:
            self.message = T(f"{self.name}: 学習 {r['n_items']} 本・{r['n_crops']} 枠・{len(r['classes'])} 種（検証用なし）", f"{self.name}: trained on {r['n_items']} videos, {r['n_crops']} crops, {len(r['classes'])} species (no validation set)")
        self.phase = "done"

    def status(self) -> dict:
        d = super().status()
        d.update(phase=self.phase, name=self.name, method=self.options.get("kind", "A"))
        return d


class ReclassifyJob(Job):
    """追加学習のモデル（または元の SpeciesNet）で、保存した特徴量から動画の種判定を付け直す（動画は読み直さない）"""

    def __init__(self, item_ids: list[int] | None, classifier: str):
        super().__init__("reclassify", dict(classifier=classifier, n=len(item_ids) if item_ids else None), T("判定の付け直し", "Re-judging"))
        self.item_ids = item_ids
        self.classifier = classifier
        self.counts = dict(changed=0, skipped=0)

    def run(self, ctx) -> None:
        from . import detect, train
        project = ctx.project
        if project is None:
            return
        db = project.db
        hub = ctx.model_hub()
        s = detect.project_settings(project)
        where = ["missing=0", "det_state=1", "cls_state=1"]
        params: list = []
        if self.item_ids:
            where.append(f"id IN ({','.join('?' * len(self.item_ids))})")
            params += list(self.item_ids)
        rows = db.q(f"SELECT id, rel_path, kind, auto_json FROM items WHERE {' AND '.join(where)} ORDER BY station, id", tuple(params))
        self.total = len(rows)
        if not rows:
            self.message = T("対象がありません", "Nothing to process")
            return
        want = self.classifier
        self.current = T("モデルを読み込み中", "Loading the model")
        hub.set_local(project, want if want.startswith("local:") else "speciesnet", s.get("speciesnet_model"))     # 方式 A なら本体は読まない
        import sys
        if "torch" in sys.modules:                     # 本体を使うとき（方式 B のモデル）だけ: PC への負荷の設定（使うコアの数。sysload.py）。方式 A は torch を読み込まないので、何もしない
            hub.apply_load()
        if hub.classifier_name is None:
            hub.classifier_name = s.get("speciesnet_model")
        project.update_settings(dict(classifier=want))
        for r in rows:
            if self.stop_flag.is_set():
                break
            self.current = r["rel_path"]
            try:
                res = train.reclassify_item(project, hub, dict(r), s)
                if res is None:
                    self.skipped += 1
                else:
                    self.done += 1
                    new = db.q1("SELECT auto_json FROM items WHERE id=?", (r["id"],))["auto_json"]
                    if new != r["auto_json"]:
                        self.counts["changed"] += 1
            except Exception as e:
                self.failed += 1
                log.warning(T("判定の付け直しに失敗 %s: %s", "Re-judging failed %s: %s"), r["rel_path"], e)
            self.message = T(f"{self.done} 本（判定が変わった {self.counts['changed']}、特徴量なし {self.skipped}、失敗 {self.failed}）", f"{self.done} items (judgement changed {self.counts['changed']}, no features {self.skipped}, failed {self.failed})")

    def status(self) -> dict:
        d = super().status()
        d.update(counts=self.counts)
        return d


class CrossImportJob(Job):
    """横断プロジェクト: 参照先から対象を取り込む（bg レーン）。
    spec: dict(mode="select", params)（参照先を直接選ぶ）/ dict(mode="catalog", ids)（目録の行）/ dict(mode="catalog_sample", filters, params)（目録から種ごとに抽出）"""

    def __init__(self, spec: dict, batch: str):
        super().__init__("cross_import", dict(mode=spec.get("mode"), batch=batch), T("参照先からの取り込み", "Importing from the sources"))
        self.spec = spec
        self.batch = batch
        self.result: dict | None = None

    def run(self, ctx) -> None:
        from . import cross
        project = ctx.project
        if project is None:
            return

        def prog(a, b, msg):
            self.done, self.total, self.current = a, b, msg or ""
        self.message = T("選んでいます", "Selecting")
        mode = self.spec.get("mode") or "select"
        if mode == "catalog":
            ids = [int(x) for x in (self.spec.get("ids") or [])]
            r = cross.catalog_import(project, ids, self.batch, dict(ids_n=len(ids)), prog, self.stop_flag.is_set)
        elif mode == "catalog_sample":
            f, params = self.spec.get("filters") or {}, self.spec.get("params") or {}
            smp = cross.catalog_sample(project, f, params)
            r = cross.catalog_import(project, smp["ids"], self.batch, dict(filters=f, params=params, counts=smp["counts"], unit=smp.get("unit"), units=smp.get("units") or []), prog, self.stop_flag.is_set)
            r["counts"] = smp["counts"]
            r["units"] = smp.get("units") or []
        elif mode == "project":                                     # 別のプロジェクト（gold_station など）の動画を組として。複数なら順に（projects）
            self.message = T("目録で探しています", "Searching the catalog")
            entries = self.spec.get("projects") or [dict(path=self.spec.get("path"), batch=self.batch, unit=self.spec.get("unit"), eval=self.spec.get("eval"))]
            r = cross.import_project_batches(project, entries, prog, self.stop_flag.is_set)
            self.batch = r["batch"]                                 # 1 つだけならその組を一覧に出す。複数なら全部
        elif mode in ("species", "stations", "all", "csv"):           # spec 自体が select_items の params
            r = cross.import_items(project, self.spec, self.batch, prog, self.stop_flag.is_set)
        else:
            r = cross.import_items(project, self.spec.get("params") or {}, self.batch, prog, self.stop_flag.is_set)
        self.result = r
        self.done = self.total = r["n"]
        if not r.get("n") and r.get("n_already") and mode in ("catalog", "catalog_sample"):
            raise RuntimeError(T(f"選ばれた動画はすべて取り込み済みです（{r['n_already']} 本）。取り込みませんでした。別の動画を選ぶには乱数の種か絞り込みを変えてください", f"All the selected videos are already imported ({r['n_already']}). Nothing was imported. To select other videos, change the random seed or the filters"))
        self.message = T(f"{r['n']} 件を取り込みました", f"Imported {r['n']} items") + (T(f"（取り込み済みで飛ばした {r['n_already']}）", f" (skipped because already imported: {r['n_already']})") if r.get("n_already") else "") + (T(f"（一覧で見つからなかった {r['n_unmatched']}）", f" (not found in the list: {r['n_unmatched']})") if r.get("n_unmatched") else "")
        if mode == "project":
            self.message = cross.project_batch_message(r)
            if r.get("n_failed") and not r.get("n_ok"):
                raise RuntimeError(self.message)                    # 全部だめなら失敗として出す
        ctx.after_scan(dict(added=r["n"]))

    def status(self) -> dict:
        d = super().status()
        d.update(result=self.result, batch=self.batch)
        return d


class CrossLaneJob(Job):
    """横断プロジェクトの長い処理（種名 CSV の読み込み、目録の作成）の土台。cross レーンで動き、開いているプロジェクトとは別に自分で横断プロジェクトを開くので、
    その間に別のプロジェクトを開いて作業できる（プロジェクトを閉じても止まらない）。project.json は update_data で項目だけ書き、終わったら開いているプロジェクトに反映する"""

    def __init__(self, kind: str, params: dict, label: str, pdir: str):
        super().__init__(kind, params, label)
        self.pdir = pdir

    def open_project(self, ctx):
        """常に自分で開く（開いているプロジェクトと同じでも。途中で閉じられたり別のプロジェクトを開かれたりしても続けられるように）→ (Project, 自分で開いた)"""
        from .project import Project
        return Project(self.pdir), True

    def sync_live(self, ctx, *keys: str) -> None:
        """終わったら、同じ横断プロジェクトが開いていれば project.json の項目を読み直させる"""
        from .paths import key
        live = getattr(ctx, "project", None)
        if live is not None and key(live.dir) == key(self.pdir):
            try:
                live.reload_data(*keys)
            except Exception as e:
                log.warning(T("project.json の読み直しに失敗: %s", "Could not re-read project.json: %s"), e)


class CatalogImportJob(CrossLaneJob):
    """横断プロジェクト: 別の横断プロジェクトから目録（参照先・対応表・行・種名 CSV のキャッシュ）を持ってくる（作り直さずに済ませる）"""

    def __init__(self, other_path: str, pdir: str = ""):
        super().__init__("cross_catalog", dict(mode="import", other=other_path), T("目録を持ってくる", "Bringing the catalog"), pdir)
        self.other_path = other_path
        self.result: dict | None = None

    def run(self, ctx) -> None:
        from . import cross
        project, owned = self.open_project(ctx)
        try:
            if not project.is_cross:
                return

            def prog(a, b, msg):
                self.done, self.total, self.current = a, b, msg or ""
            self.message = T("別の横断プロジェクトから写しています", "Copying from another cross project")
            r = cross.import_catalog_from(project, self.other_path, prog, self.stop_flag.is_set)
            self.result = r
            self.done = self.total = r["n"]
            self.message = T(f"目録 {r['n']:,} 本を {r['from_dir']} から持ってきました", f"Brought the catalog of {r['n']:,} videos from {r['from_dir']}") + (T(f"（種名 CSV のキャッシュ {r['n_cache']}）", f" (labels CSV caches: {r['n_cache']})") if r["n_cache"] else "") \
                + (T("。対応表か種リストが違うので「当て直し」が要ります", ". The label map or the species list differs, so the mapping must be re-applied") if "labels" in r["stale"] else "")
        finally:
            if owned:
                project.close()
            self.sync_live(ctx, "catalog")


class CatalogBuildJob(CrossLaneJob):
    """横断プロジェクト: 目録（参照先の全動画の目録）を作り直す。mode: full（全部作り直す）/ remap（対応表だけ当て直す）/ auto（対応表か種リストしか変わっていなければ remap、それ以外は full）"""

    def __init__(self, mode: str = "full", pdir: str = ""):
        super().__init__("cross_catalog", dict(mode=mode), T("目録の作成", "Building the catalog"), pdir)
        self.mode = mode
        self.result: dict | None = None

    def run(self, ctx) -> None:
        from . import cross
        project, owned = self.open_project(ctx)
        try:
            if not project.is_cross:
                return

            def prog(a, b, msg):
                self.done, self.total, self.current = a, b, msg or ""
            mode = self.mode
            if mode == "auto":                       # 対応表（か種リスト）しか変わっていなければ当て直し。参照先が変わった・古い形式・まだない → 作り直し
                st = cross.catalog_status(project)
                mode = "remap" if (st["built"] and st["n"] and all(r == "labels" for r in st["reasons"])) else "full"
            if mode == "remap":
                self.label = T("目録の対応の当て直し", "Re-applying the mapping to the catalog")
                self.message = T("表記の組ごとに種を当て直しています", "Re-deriving the species for each combination of names")
                r = cross.remap_catalog(project, prog, self.stop_flag.is_set)
                self.result = r
                self.done = self.total = max(r["n_combos"], 1)
                self.message = T(f"対応を当て直しました（変わった行 {r['n_changed']:,}）", f"Mapping re-applied (rows changed: {r['n_changed']:,})")
                return
            self.message = T("参照先を読んでいます", "Reading the sources")
            r = cross.build_catalog(project, prog, self.stop_flag.is_set)
            self.result = r
            self.done = self.total = r["n"]
            self.message = (T("止めました: ", "Stopped: ") if self.stop_flag.is_set() else "") + T(f"目録 {r['n']} 本（", f"catalog of {r['n']} videos (") + " · ".join(f"{k} {v}" for k, v in r["by_source"].items()) + T("）", ")")
            if r["n"] == 0 and not self.stop_flag.is_set():
                self.message += T("。参照先の調査回に TrapNote のプロジェクトも種名の CSV の行もありません。親フォルダ（下に調査回が並ぶ）か調査回のフォルダを登録しているか、" \
                                "種名の CSV（親フォルダか調査回フォルダの直下）があるかを 1 の段の表で確かめてください。種名のない新しい調査回なら「フォルダを走査する」を付けて作り直す", ". The seasons of the sources have neither a TrapNote project nor rows in a labels CSV. In the table of step 1, check that a parent folder (with the seasons below it) or a season folder is registered, and that a labels CSV exists (directly under the parent folder or the season folder). For a new season without species names, create the project again with the folder scan turned on")
        finally:
            if owned:
                project.close()
            self.sync_live(ctx, "catalog")


class LabelsJob(CrossLaneJob):
    """横断プロジェクト: 親フォルダ参照の種名 CSV を読む（数十万行・NAS だと分単位でかかるので裏で。読んだものは cache/labels に残す）"""

    def __init__(self, name: str, pdir: str = ""):
        super().__init__("cross_labels", dict(name=name), T(f"種名の CSV の読み込み（{name}）", f"Reading the labels CSV ({name})"), pdir)
        self.name = name

    def run(self, ctx) -> None:
        from . import cross
        project, owned = self.open_project(ctx)
        try:
            if not project.is_cross:
                return
            s = cross.source_by_name(project, self.name)
            if s is None or s.get("kind") != "tree":
                return

            def prog(a, b, msg):
                self.done, self.total, self.current = a, b, msg or ""
            self.message = T("大きな CSV では数分かかります", "A large CSV takes a few minutes")
            lab = cross._labels(project, s, prog, self.stop_flag.is_set)
            self.done = self.total = max(self.total, 1)
            if self.stop_flag.is_set():
                self.message = T("止めました（読んだ分は捨てました）", "Stopped (what had been read was discarded)")
                return
            self.message = T(f"{len(lab['rows']):,} 件（{', '.join(os.path.basename(f['path']) for f in lab['files'])}）", f"{len(lab['rows']):,} rows ({', '.join(os.path.basename(f['path']) for f in lab['files'])})") + (T(f" · 対応しない種名 {sum(n for _, n in lab['unmapped'])}", f" · unmapped species names: {sum(n for _, n in lab['unmapped'])}") if lab["unmapped"] else "")
        finally:
            if owned:
                project.close()

    def status(self) -> dict:
        return dict(super().status(), name=self.name)


class CrossRemoveJob(Job):
    """横断プロジェクト: 取り込んだ対象を外す（組 / 絞り込み / 全部。動画本体には触らない）"""

    def __init__(self, spec: dict):
        super().__init__("cross_remove", dict(batch=spec.get("batch"), all=bool(spec.get("all")), drop_log=bool(spec.get("drop_log"))), T("取り込みの取り消し", "Undoing the import"))
        self.spec = spec
        self.result: dict | None = None

    def run(self, ctx) -> None:
        from . import cross
        project = ctx.project
        if project is None:
            return

        def prog(a, b, msg):
            self.done, self.total, self.current = a, b, msg or ""
        self.message = T("対象から外しています", "Removing from the project")
        r = cross.remove_items(project, self.spec.get("batch"), self.spec.get("filters"), bool(self.spec.get("all")), prog, self.stop_flag.is_set, drop_log=bool(self.spec.get("drop_log")))
        self.result = r
        self.done = self.total = r["n"]
        self.message = T(f"{r['n']:,} 件を対象から外しました（動画は消していません）", f"Removed {r['n']:,} items from the project (the videos were not deleted)") + (T("（取り込みの記録も消しました）", " (the import records were deleted too)") if self.spec.get("drop_log") else "")


class CrossSyncJob(Job):
    """横断プロジェクト: 判定の書き戻し（push: 横断 → 参照先）/ 再取得（pull: 参照先 → 横断）"""

    def __init__(self, direction: str, by: str | None, overwrite: bool):
        super().__init__("cross_sync", dict(direction=direction), T("判定の書き戻し", "Writing judgements back") if direction == "push" else T("判定の再取得", "Pulling judgements"))
        self.direction = direction
        self.by = by
        self.overwrite = overwrite
        self.result: dict | None = None

    def run(self, ctx) -> None:
        from . import cross
        project = ctx.project
        if project is None:
            return

        def prog(a, b, msg):
            self.done, self.total, self.current = a, b, msg or ""
        r = cross.sync_apply(project, self.direction, self.by or "", self.overwrite, prog, self.stop_flag.is_set)
        self.result = r
        self.message = T(f"{r['n']} 件を{'書き戻し' if self.direction == 'push' else '再取得し'}ました", f"{r['n']} judgements {'written back' if self.direction == 'push' else 'pulled'}") + (T(f"（衝突で飛ばした {r['n_skipped']}）", f" (skipped because of conflicts: {r['n_skipped']})") if r["n_skipped"] else "")

    def status(self) -> dict:
        d = super().status()
        d.update(result=self.result)
        return d


class CrossCopyJob(Job):
    """横断プロジェクト: 対象の動画をフォルダへ写す"""

    def __init__(self, out_dir: str, filters: dict | None):
        super().__init__("cross_copy", dict(out_dir=out_dir), T("動画のコピー", "Copying videos"))
        self.out_dir = out_dir
        self.filters = filters
        self.result: dict | None = None

    def run(self, ctx) -> None:
        from . import cross
        project = ctx.project
        if project is None:
            return

        def prog(a, b, msg):
            self.done, self.total, self.current = a, b, msg or ""
        r = cross.copy_videos(project, self.out_dir, self.filters, prog, self.stop_flag.is_set, int(ctx.settings.get("copy_workers", 3) or 3))
        self.result = r
        self.done = self.total = r["n"]
        self.message = (T(f"止めました: {r['n']} 本まで", f"Stopped after {r['n']} videos") if r.get("stopped") else T(f"{r['n']} 本", f"{r['n']} videos")) + (T(f"（{r['speed']}、{r['seconds'] / 60:.0f} 分）", f" ({r['speed']}, {r['seconds'] / 60:.0f} min)") if r.get("speed") else "") + T(f" を {r['out_dir']} に写しました", f" copied to {r['out_dir']}") + (T(f"（見つからない {r['n_missing']}）", f" (not found: {r['n_missing']})") if r["n_missing"] else "")

    def status(self) -> dict:
        d = super().status()
        d.update(result=self.result)
        return d


class SubsetExportJob(Job):
    """選んだ対象を動画と判定ごと別のフォルダへ写し、そこに新しいプロジェクトを作る（bg レーン。どのプロジェクトからでも）"""

    def __init__(self, ids: list[int], out_dir: str, copy_videos: bool = True, name: str = "", convert: bool = True):
        super().__init__("subset_export", dict(out_dir=out_dir, name=name, n=len(ids), convert=convert), T("別のフォルダへ写す", "Copy to another folder"))
        self.ids = ids
        self.out_dir = out_dir
        self.copy_videos = copy_videos
        self.name = name
        self.convert = convert
        self.result: dict | None = None

    def run(self, ctx) -> None:
        from . import cross
        project = ctx.project
        if project is None:
            return

        def prog(a, b, msg):
            self.done, self.total, self.current = a, b, msg or ""
        workers = int(ctx.settings.get("copy_workers", 3) or 3)
        ffmpeg, ffprobe = media.find_ffmpeg(ctx.settings.get("ffmpeg_path", ""))
        r = cross.export_subset(project, self.ids, self.out_dir, self.copy_videos, prog, self.stop_flag.is_set, self.name, workers,
                                convert=self.convert, ffmpeg=ffmpeg, ffprobe=ffprobe, crf=int(project.setting("archive_crf") or 19))
        self.result = r
        self.done = r["n"] + r["n_missing"] + r["n_skipped"]
        self.total = len(self.ids)
        sp = T(f"、{r['speed']}、{r['seconds'] / 60:.0f} 分", f", {r['speed']}, {r['seconds'] / 60:.0f} min") if r.get("speed") else ""
        conv = T(f"（MP4 に変換 {r['n_converted']}、{r['encoder']}", f" (converted to MP4: {r['n_converted']}, {r['encoder']}") + (T(f"、変換できずそのまま {r['n_convert_failed']}", f", copied unconverted because the conversion failed: {r['n_convert_failed']}") if r.get("n_convert_failed") else "") + T("）", ")") if r.get("n_converted") or r.get("n_convert_failed") else ""
        self.message = (T(f"止めました: {r['n']} 本を写したところまで（残り {r['n_left']}。同じ写す先でやり直せば続きから）", f"Stopped after copying {r['n']} videos ({r['n_left']} left; run it again with the same destination to continue)") if r.get("stopped") else T(f"{r['n']} 本（{sp.lstrip('、')}）を {r['dataset_dir']} に写しました{conv}", f"{r['n']} videos ({sp.lstrip(', ')}) copied to {r['dataset_dir']}{conv}")) \
            + T(f"（調査回プロジェクト。判定は {r['project_dir']}）", f" (a season project; the judgements are in {r['project_dir']})") + (T(f"（見つからない {r['n_missing']}）", f" (not found: {r['n_missing']})") if r["n_missing"] else "") + (T(f"（写してあった {r['n_skipped']}）", f" (already copied: {r['n_skipped']})") if r["n_skipped"] else "") \
            + (T(f"（そこにあった空の横断プロジェクトは {r['renamed_cross']} に名前を変えました）", f" (the empty cross project that was there was renamed to {r['renamed_cross']})") if r.get("renamed_cross") else "")

    def status(self) -> dict:
        d = super().status()
        d.update(result=self.result)
        return d


class FilesOutJob(Job):
    """選んだ対象の動画・画像ファイルだけを別のフォルダへ写す（右クリック「動画ファイルを書き出す…」。判定は写さない。bg レーン）"""

    def __init__(self, ids: list[int], out_dir: str, keep_tree: bool = True, convert: bool = False, rows: list[dict] | None = None):
        super().__init__("files_out", dict(out_dir=out_dir, n=len(rows) if rows is not None else len(ids), keep_tree=keep_tree, convert=convert), T("動画ファイルの書き出し", "Exporting video files"))
        self.ids = ids
        self.rows = rows                              # 横断の目録から（cross.catalog_files）。あれば ids の代わり
        self.out_dir = out_dir
        self.keep_tree = keep_tree
        self.convert = convert
        self.result: dict | None = None

    def run(self, ctx) -> None:
        from . import files_out
        project = ctx.project
        if project is None:
            return

        def prog(a, b, msg):
            self.done, self.total, self.current = a, b, msg or ""
        workers = int(ctx.settings.get("copy_workers", 3) or 3)
        ffmpeg, ffprobe = media.find_ffmpeg(ctx.settings.get("ffmpeg_path", ""))
        r = files_out.export_files(project, self.ids, self.out_dir, self.keep_tree, self.convert, prog, self.stop_flag.is_set, workers,
                                   ffmpeg=ffmpeg, ffprobe=ffprobe, crf=int(project.setting("archive_crf") or 19), rows=self.rows)
        self.result = r
        self.done = r["n"] + r["n_same"] + r["n_missing"]
        self.total = len(self.rows) if self.rows is not None else len(self.ids)
        sp = T(f"、{r['speed']}、{r['seconds'] / 60:.0f} 分", f", {r['speed']}, {r['seconds'] / 60:.0f} min") if r.get("speed") else ""
        conv = T(f"（MP4 に変換 {r['n_converted']}、{r['encoder']}", f" (converted to MP4: {r['n_converted']}, {r['encoder']}") + (T(f"、変換できずそのまま {r['n_convert_failed']}", f", copied unconverted because the conversion failed: {r['n_convert_failed']}") if r.get("n_convert_failed") else "") + T("）", ")") if r.get("n_converted") or r.get("n_convert_failed") else ""
        self.message = (T(f"止めました: {r['n']} 本を写したところまで（残り {r['n_left']}。同じ書き出し先でやり直せば続きから）", f"Stopped after copying {r['n']} videos ({r['n_left']} left; run it again with the same destination to continue)") if r.get("stopped") else T(f"{r['n']} 本{('（' + sp.lstrip('、') + '）') if sp else ''}を {r['out_dir']} に書き出しました", f"{r['n']} videos{(' (' + sp.lstrip(', ') + ')') if sp else ''} exported to {r['out_dir']}")) \
            + conv + (T("（階層のまま）", " (folder structure kept)") if r.get("keep_tree") else T("（フォルダ名_ファイル名）", " (named folder_file)")) + (T(f"（見つからない {r['n_missing']}）", f" (not found: {r['n_missing']})") if r["n_missing"] else "") + (T(f"（あったので飛ばした {r['n_same']}）", f" (skipped because already there: {r['n_same']})") if r["n_same"] else "")

    def status(self) -> dict:
        d = super().status()
        d.update(result=self.result)
        return d


class YoloImportJob(Job):
    """YOLO 形式の学習データ（<種>/images + <種>/labels）の取り込み（bg レーン。枚数が多いので裏で）"""

    def __init__(self, mapping: dict, options: dict, by: str | None):
        super().__init__("yolo", dict(n_folders=len(mapping)), T("YOLO ラベルの取り込み", "Importing YOLO labels"))
        self.mapping = mapping
        self.options = options
        self.by = by
        self.result: dict | None = None

    def run(self, ctx) -> None:
        from . import yolo
        project = ctx.project
        if project is None:
            return

        def prog(a, b):
            self.done, self.total = a, b
            if self.stop_flag.is_set():
                raise RuntimeError(T("止めました", "Stopped"))
        self.message = T("読み込み中", "Reading")
        r = yolo.import_yolo(project, self.mapping, self.by, bool(self.options.get("as_verified", True)), bool(self.options.get("set_station", True)),
                             bool(self.options.get("overwrite_verified")), prog, bool(self.options.get("station_only")))
        self.result = r
        self.done = self.total = r["items"]
        self.message = T(f"{r['items']} 枚（枠 {r['boxes']}、枠なし {r['no_boxes']}、確認済みで飛ばした {r['skipped_verified']}、季節・地点を付けた {r['station_set']}）", f"{r['items']} images (boxes {r['boxes']}, without boxes {r['no_boxes']}, skipped because verified {r['skipped_verified']}, season and station set {r['station_set']})")

    def status(self) -> dict:
        d = super().status()
        d.update(result=self.result)
        return d


class YoloExportJob(Job):
    """検出枠を YOLO 形式で書き出す（bg レーン。動画はフレームを切り出すので裏で）"""

    def __init__(self, options: dict):
        super().__init__("yolo_export", dict(out=options.get("out_dir")), T("YOLO 形式の書き出し", "Exporting in YOLO format"))
        self.options = options
        self.result: dict | None = None

    def run(self, ctx) -> None:
        from . import yolo
        project = ctx.project
        if project is None:
            return
        o = self.options

        def prog(a, b):
            self.done, self.total = a, b
        self.message = T("書き出し中", "Exporting")
        r = yolo.export_yolo(project, o.get("out_dir") or "", o.get("filters") or {}, bool(o.get("per_species", True)), o.get("class_mode") or "animal0",
                             bool(o.get("write_images", True)), bool(o.get("in_place")), prog, self.stop_flag.is_set, o.get("frames") or "anchor")
        self.result = r
        self.done = self.total = r["items"]
        self.message = T(f"{r['items']} 件（画像 {r['images']}、ラベル {r['labels']}、枠 {r['boxes']}、飛ばした {r['skipped']}）→ {r['out_dir']}", f"{r['items']} items (images {r['images']}, label files {r['labels']}, boxes {r['boxes']}, skipped {r['skipped']}) → {r['out_dir']}")

    def status(self) -> dict:
        d = super().status()
        d.update(result=self.result)
        return d


class ScanJob(Job):
    def __init__(self):
        super().__init__("scan", {}, T("フォルダの走査", "Folder scan"))

    def run(self, ctx) -> None:
        from . import scan as scan_mod
        project = ctx.project
        if project is None or not project.root:
            return
        if project.is_cross:                              # 横断プロジェクトは走査しない: 参照先の動画があるかだけ確かめる
            from . import cross
            self.label = T("動画の確認", "Checking the videos")
            self.message = T("参照先の動画を確かめています", "Checking the videos of the sources")

            def prog2(a, b, where):
                self.done, self.total, self.current = a, b, where
            res = cross.check_missing(project, prog2, self.stop_flag.is_set)
            self.done = self.total = res["found"]
            self.message = T(f"{res['found']} 件（見つからない {res['gone']}、戻った {res['back']}）", f"{res['found']} items (missing {res['gone']}, back {res['back']})")
            ctx.after_scan(res)
            return
        self.message = T("走査中", "Scanning")

        def prog(n, where):
            self.done = n
            self.current = where

        found = scan_mod.walk_media(project.root, project.setting("skip_names"), prog, self.stop_flag.is_set)
        if self.stop_flag.is_set():
            return
        self.current = T("登録中", "Registering")
        res = scan_mod.register(project, found)
        self.total = res["found"]
        self.done = res["found"]
        self.message = (T(f"{res['found']} 件（追加 {res['added']}、変更 {res['changed']}、見つからない {res['gone']}", f"{res['found']} items (added {res['added']}, changed {res['changed']}, missing {res['gone']}")
                        + (T(f"、大文字と小文字だけが違う名前のため登録しない {res['same_name']}", f", not registered because the name differs only in letter case: {res['same_name']}") if res.get("same_name") else "") + T("）", ")"))
        ctx.after_scan(res)
