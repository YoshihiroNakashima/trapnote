"""有効範囲（手で描く多角形）と、滞在時間の手動計測

areacheck（RESTimer）の「有効範囲」の手描きと「手動計測」を TrapNote に移したもの（確認事項 175 回目。177 回目に、使い方に合わせて作り直した）。
有効範囲の自動検出と、検出枠・姿勢推定による自動の測定は移していない。

有効範囲（areas 表）
  動画を止めたコマ（か静止画）の上に描いた多角形。頂点は、画像の左上を (0, 0)、右下を (1, 1) とした比で持つ
  （再生用に縮めた動画の上で描いても、元の動画の画素に直せる）。書き出すときに画素の座標に直す。
  1 つの地点（同じフォルダ）に 1 つ。描き終えた時点で画面が保存し、その地点の動画に出し続ける（消すまで）。地点が変われば、その地点のものに替わる（なければ出ない）。
  頂点を直すだけなら、描いたコマはそのまま（polygon_only）。描き直すと、そのとき見ていたコマのものになり、前のものと置き換わる（replace）。
  同じフォルダにないときは、同じ地点・同じ調査回のものを使う。持ち寄りなどで 1 つの地点にいくつもあるときは、撮影の日時がいちばん近いもの

滞在時間（stay / stay_passes 表）
  動画ごとの「通過」（範囲に入ってから出るまで）の侵入・退出（秒）と打ち切り（動画の終わりまで範囲の中にいて、出た時刻が分からない = 1）。
  侵入回数（stay.entries。有効範囲に入った回数）は、通過の記録とは別に持つ: 空 = 入れていない、0 = 侵入なし。画面は、測った時点で通過の数を入れ、人が直せる。
  2 種以上が付いた動画は、通過にも侵入回数にも種を付けられる。
  一覧に出すために、items.stay_state（0 未 / 1 計測済み / 2 侵入なし）と items.stay_sec（合計の秒）にも写す

書き出し（export）
  <調査回>_staytime_passes.csv（通過ごと）と <調査回>_staytime_videos.csv（動画ごと。n_entries = 侵入回数）。計測の列の名前は areacheck の書き出しと同じ
  （source, rel_path, video, pass_no, start_sec, end_sec, censored, duration_sec, no_entry, manual_passes, manual_stay_total, manual_censored）。
  前に TrapNote の CSV と同じ Season, Station, File, DateTime, DateTimeCorrected, Species を付ける。
  <調査回>_areas.csv と areas/<フォルダ>/<名前>.json（areacheck の JSON と同じ形）、そのコマの静止画。
  ふつうの CSV の書き出し（export.export_csv）にも、滞在時間の列（CSV_COLS）が入る"""
from __future__ import annotations

import csv
import json
import logging
import os
import shutil
from datetime import datetime

from .db import Database, now_iso
from .lang import T

log = logging.getLogger(__name__)

NOT_MEASURED = ("empty", "area")          # 通過の種にならない固定項目（動物なし、有効範囲の動画）
MAX_POINTS = 400                          # 枠の頂点の上限（多すぎる入力を受けない）
MAX_PASSES = 200                          # 1 本の動画の通過の上限
EFF_DT = "COALESCE(s.datetime_corrected, s.datetime)"


# ---------- 小道具 ----------
def _num(v, lo: float | None = None, hi: float | None = None):
    """数にする。数でなければ None。lo / hi があれば、その中に収める"""
    if v is None or v == "" or isinstance(v, bool):
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    if x != x or x in (float("inf"), float("-inf")):
        return None
    if lo is not None:
        x = max(lo, x)
    if hi is not None:
        x = min(hi, x)
    return x


def _parse_dt(s) -> datetime | None:
    try:
        return datetime.strptime(str(s)[:19], "%Y/%m/%d %H:%M:%S")
    except (TypeError, ValueError):
        return None


def clean_polygon(points) -> list[list[float]]:
    """頂点の並び [[x, y], ...]（0〜1 の比）を確かめて、そろえる。3 点に満たない・数でないものは ValueError。
    0〜1 の外は端に寄せ、続けて同じ点は 1 つにする（ダブルクリックで閉じたときの重なり）"""
    if not isinstance(points, (list, tuple)):
        raise ValueError(T("有効範囲の頂点がありません", "The effective area has no vertices"))
    out: list[list[float]] = []
    for pt in points[:MAX_POINTS + 1]:
        if not isinstance(pt, (list, tuple)) or len(pt) < 2:
            raise ValueError(T("有効範囲の頂点の形が正しくありません", "A vertex of the effective area is malformed"))
        x, y = _num(pt[0], 0.0, 1.0), _num(pt[1], 0.0, 1.0)
        if x is None or y is None:
            raise ValueError(T("有効範囲の頂点の形が正しくありません", "A vertex of the effective area is malformed"))
        q = [round(x, 5), round(y, 5)]
        if not out or q != out[-1]:
            out.append(q)
    if len(out) > 1 and out[0] == out[-1]:
        out.pop()
    if len(points) > MAX_POINTS:
        raise ValueError(T(f"有効範囲の頂点が多すぎます（{MAX_POINTS} 点まで）", f"The effective area has too many vertices (up to {MAX_POINTS})"))
    if len(out) < 3:
        raise ValueError(T("有効範囲は 3 点以上で描いてください", "Draw the effective area with three or more vertices"))
    return out


def polygon_px(polygon: list, width, height) -> list[list[float]]:
    """比の頂点を、幅 width・高さ height の画像の画素の座標に（小数 1 桁。areacheck の JSON と同じ）"""
    w, h = float(width or 0), float(height or 0)
    return [[round(x * w, 1), round(y * h, 1)] for x, y in polygon]


def area_px(pts: list) -> int:
    """多角形の面積（画素。靴ひもの公式）"""
    n = len(pts)
    if n < 3:
        return 0
    s = 0.0
    for i in range(n):
        x1, y1 = pts[i]
        x2, y2 = pts[(i + 1) % n]
        s += x1 * y2 - x2 * y1
    return int(round(abs(s) / 2))


def union_len(ivs) -> float:
    """区間の集まりの、重なりを除いた長さ（少なくとも 1 頭が範囲にいた時間）"""
    ivs = sorted((a, b) for a, b in ivs if a is not None and b is not None and b > a)
    total, cur = 0.0, None
    for a, b in ivs:
        if cur is None or a > cur[1]:
            if cur:
                total += cur[1] - cur[0]
            cur = [a, b]
        else:
            cur[1] = max(cur[1], b)
    if cur:
        total += cur[1] - cur[0]
    return total


# ---------- 有効範囲の枠 ----------
def _area_dict(r, own: bool = False, scope: str = "", n: int = 1) -> dict:
    try:
        poly = json.loads(r["polygon"] or "[]")
    except (TypeError, ValueError):
        poly = []
    return dict(item_id=r["item_id"], own=own, scope=scope, n_candidates=n, polygon=poly, t_sec=r["t_sec"], frame_index=r["frame_index"],
                width=r["width"], height=r["height"], status=r["status"], note=r["note"] or "", saved_by=r["saved_by"] or "", saved_at=r["saved_at"] or "",
                name=r["name"], rel_path=r["rel_path"], folder=r["folder"], kind=r["kind"], datetime=r["dt"])


_AREA_SQL = (f"SELECT a.*, s.name, s.rel_path, s.folder, s.kind, {EFF_DT} AS dt FROM areas a JOIN items s ON s.id = a.item_id ")


def _nearest(rows: list, dt):
    """いくつもある有効範囲から 1 つ選ぶ: 撮影の日時（dt）にいちばん近いもの。日時が分からなければ（近さが同じなら）、最後に保存したもの"""
    t0 = _parse_dt(dt)

    def gap(r) -> float:
        t = _parse_dt(r["dt"])
        return abs((t - t0).total_seconds()) if (t and t0) else float("inf")

    rows = sorted(rows, key=lambda r: r["saved_at"] or "", reverse=True)      # min は、同じ値のうち先のものを返す
    return min(rows, key=gap)


class AreaIndex:
    """書き出し用: 有効範囲を一度だけ読んで、動画ごとに「どれを使うか」を引く（area_for と同じ規則。動画 1 本ごとに問い合わせない）"""

    def __init__(self, db: Database):
        self.own: dict[int, dict] = {}
        self.by_folder: dict[str, list] = {}
        self.by_station: dict[tuple, list] = {}
        for r in db.q(f"SELECT a.item_id, a.saved_at, s.rel_path, s.folder, s.station, s.season, {EFF_DT} AS dt FROM areas a JOIN items s ON s.id = a.item_id"):
            d = dict(r)
            self.own[d["item_id"]] = d
            self.by_folder.setdefault(d["folder"], []).append(d)
            if (d["station"] or "") != "":
                self.by_station.setdefault((d["station"], d["season"] or ""), []).append(d)

    def pick(self, it: dict) -> dict | None:
        """it = items の行（id, folder, station, season, datetime, datetime_corrected）"""
        if it["id"] in self.own:
            return self.own[it["id"]]
        rows = self.by_folder.get(it["folder"])
        if not rows and (it.get("station") or "") != "":
            rows = self.by_station.get((it["station"], it.get("season") or ""))
        return _nearest(rows, it.get("datetime_corrected") or it.get("datetime")) if rows else None


def get_area(db: Database, item_id: int) -> dict | None:
    """この対象のフレームに描いた枠"""
    r = db.q1(_AREA_SQL + "WHERE a.item_id=?", (item_id,))
    return _area_dict(r, own=True, scope="own") if r else None


def area_for(db: Database, item_id: int) -> dict | None:
    """この対象に使う枠。自分に描いてあればそれ。なければ同じフォルダ（地点）の枠、それもなければ同じ地点・同じ調査回の枠。
    いくつもあれば、撮影の日時がいちばん近いもの（日時が分からなければ、最後に保存したもの）"""
    own = get_area(db, item_id)
    if own:
        return own
    it = db.q1("SELECT folder, station, season, COALESCE(datetime_corrected, datetime) AS dt FROM items WHERE id=?", (item_id,))
    if it is None:
        return None
    rows = db.q(_AREA_SQL + "WHERE s.folder = ?", (it["folder"],))
    scope = "folder"
    if not rows and (it["station"] or "") != "":
        rows = db.q(_AREA_SQL + "WHERE s.station = ? AND COALESCE(s.season, '') = ?", (it["station"], it["season"] or ""))
        scope = "station"
    if not rows:
        return None
    best = _nearest(rows, it["dt"])
    return _area_dict(best, own=False, scope=scope, n=len(rows))


def scope_count(db: Database, item_id: int) -> int:
    """この対象と同じフォルダ（地点）にある動画の数（枠を保存したときに「この地点の動画 n 本に使います」と知らせる）"""
    it = db.q1("SELECT folder FROM items WHERE id=?", (item_id,))
    if it is None:
        return 0
    return int(db.scalar("SELECT COUNT(*) FROM items WHERE folder=? AND kind='video' AND missing=0", (it["folder"],)) or 0)


def _same_scope(db: Database, a: int, b: int) -> bool:
    """2 つの対象が同じ地点か（同じフォルダ、または同じ地点・同じ調査回）"""
    ra = db.q1("SELECT folder, station, season FROM items WHERE id=?", (a,))
    rb = db.q1("SELECT folder, station, season FROM items WHERE id=?", (b,))
    if ra is None or rb is None:
        return False
    if ra["folder"] == rb["folder"]:
        return True
    return (ra["station"] or "") != "" and ra["station"] == rb["station"] and (ra["season"] or "") == (rb["season"] or "")


def save_area(db: Database, item_id: int, body: dict, by: str) -> dict:
    """有効範囲を保存する（その対象にもうあれば置き換える）。
    body: polygon=[[x, y], ...]（0〜1 の比）, t_sec（動画の秒）, width, height（画面で見ていたメディアの画素数）, note,
          polygon_only=True（頂点を直しただけ: もうある記録の頂点だけを替え、描いたコマはそのまま）,
          replace=<対象の番号>（描き直した: 同じ地点の、その対象の有効範囲を消して、これに置き換える。1 つの地点に 1 つ）"""
    it = db.q1("SELECT id, kind, width, height, fps FROM items WHERE id=?", (item_id,))
    if it is None:
        raise KeyError(item_id)
    poly = clean_polygon(body.get("polygon"))
    now = now_iso()
    if body.get("polygon_only") and db.q1("SELECT 1 FROM areas WHERE item_id=?", (item_id,)) is not None:
        with db.tx() as c:
            c.execute("UPDATE areas SET polygon=?, saved_by=?, saved_at=? WHERE item_id=?", (json.dumps(poly), by or "", now, item_id))
            c.execute("UPDATE items SET updated_at=? WHERE id=?", (now, item_id))
        return dict(area=get_area(db, item_id), n_videos=scope_count(db, item_id), replaced=None)
    t = _num(body.get("t_sec"), 0.0) if it["kind"] == "video" else None
    fps = _num(it["fps"]) or _num(body.get("fps"))
    fi = int(t * fps + 1e-3) if (t is not None and fps) else None           # 表示しているコマ = その時刻を含むコマ（四捨五入ではなく切り捨て）
    w = int(it["width"] or 0) or int(_num(body.get("width"), 0) or 0) or None     # 元のメディアの画素数（分からなければ、画面で見ていたもの）
    h = int(it["height"] or 0) or int(_num(body.get("height"), 0) or 0) or None
    note = str(body.get("note") or "").strip()[:500]
    replaced = None
    try:
        old = int(body.get("replace")) if body.get("replace") not in (None, "") else None
    except (TypeError, ValueError):
        old = None
    with db.tx() as c:
        c.execute("INSERT INTO areas(item_id, polygon, t_sec, frame_index, width, height, status, note, saved_by, saved_at) VALUES(?,?,?,?,?,?,?,?,?,?) "
                  "ON CONFLICT(item_id) DO UPDATE SET polygon=excluded.polygon, t_sec=excluded.t_sec, frame_index=excluded.frame_index, width=excluded.width, "
                  "height=excluded.height, status=excluded.status, note=excluded.note, saved_by=excluded.saved_by, saved_at=excluded.saved_at",
                  (item_id, json.dumps(poly), t, fi, w, h, "manual", note, by or "", now))
        c.execute("UPDATE items SET area_state=1, updated_at=? WHERE id=?", (now, item_id))
        if old is not None and old != item_id and _same_scope(db, item_id, old):        # ほかの地点のものは、頼まれても消さない
            if c.execute("DELETE FROM areas WHERE item_id=?", (old,)).rowcount:
                c.execute("UPDATE items SET area_state=0, updated_at=? WHERE id=?", (now, old))
                replaced = old
    return dict(area=get_area(db, item_id), n_videos=scope_count(db, item_id), replaced=replaced)


def delete_area(db: Database, item_id: int) -> dict:
    with db.tx() as c:
        n = c.execute("DELETE FROM areas WHERE item_id=?", (item_id,)).rowcount
        c.execute("UPDATE items SET area_state=0, updated_at=? WHERE id=?", (now_iso(), item_id))
    return dict(deleted=n, area=area_for(db, item_id))


# ---------- 滞在時間の手動計測 ----------
def measurable_species(db: Database, item_id: int) -> list[str]:
    """通過の種になりうる種のコード（その動画に付いている判定から、動物なしと有効範囲を除く。付けた順）"""
    out: list[str] = []
    for r in db.q("SELECT species FROM judgements WHERE item_id=? ORDER BY id", (item_id,)):
        if r["species"] not in NOT_MEASURED and r["species"] not in out:
            out.append(r["species"])
    return out


def clean_passes(items) -> list[dict]:
    """通過の並びをそろえる。開始も終了もない行は捨てる（画面に出しているだけの空の行）。秒は小数 2 桁"""
    out: list[dict] = []
    for r in (items or [])[:MAX_PASSES]:
        if not isinstance(r, dict):
            continue
        s, e = _num(r.get("start_sec"), 0.0), _num(r.get("end_sec"), 0.0)
        if s is None and e is None:
            continue
        sp = str(r.get("species") or "").strip().lower()[:80] or None
        out.append(dict(start_sec=None if s is None else round(s, 2), end_sec=None if e is None else round(e, 2),
                        censored=1 if r.get("censored") in (1, "1", True, "true", "True") else 0,
                        species=sp, note=str(r.get("note") or "").strip()[:200]))
    return out


def clean_entries(v) -> dict[str, int]:
    """侵入回数をそろえる: {種のコード（その動画の種なら ""）: 回数}。数 1 つだけなら {"": 数}。空・数でないものは入れない（= 入れていない）"""
    if v is None or v == "":
        return {}
    if not isinstance(v, dict):
        v = {"": v}
    out: dict[str, int] = {}
    for k, n in list(v.items())[:50]:
        x = _num(n, 0, 9999)
        if x is None:
            continue
        out[str(k or "").strip().lower()[:80]] = int(round(x))
    return out


def is_no_entry(passes: list, entries: dict) -> bool:
    """侵入なし: 通過の記録がなく、侵入回数が入っていて、どれも 0"""
    return not passes and bool(entries) and all(n == 0 for n in entries.values())


def totals(passes: list[dict]) -> dict:
    ivs = [(r["start_sec"], r["end_sec"]) for r in passes]
    total = sum(b - a for a, b in ivs if a is not None and b is not None and b > a)
    return dict(n_passes=len(passes), total_sec=round(float(total), 2), any_sec=round(float(union_len(ivs)), 2), n_censored=sum(1 for r in passes if r["censored"]))


def split_by_species(m: dict, codes: list[str]) -> list[tuple[str, list[dict], int | None]]:
    """計測 m（get_stay・load_all の形）を、種ごとに分ける: [(種のコード（種がなければ ""）, その種の通過, その種の侵入回数（入れていなければ None）)]。
    codes = その動画に付いている、通過の種になりうる種（付けた順。measurable_species）。
    種を付けていない通過と侵入回数（""）は、はじめの種のもの。いまは付いていない種のもの（測ったあとで種を変えた）も、はじめの種に寄せる（捨てない）"""
    groups = list(codes) or [""]
    first = groups[0]
    ent = m.get("entries") or {}
    out = []
    for code in groups:
        mine = [x for x in m["passes"] if (x["species"] or first) == code or (x["species"] not in groups and code == first)]
        if code == first:
            vals = ([ent[first]] if first in ent else []) + [v for k, v in ent.items() if k != first and k not in groups]
            n = sum(vals) if vals else None
        else:
            n = ent.get(code)
        out.append((code, mine, n))
    return out


# CSV の書き出し（export.export_csv）の終わりに足す、滞在時間の列。画面の表と同じ並び（侵入・退出・打ち切り・滞在）と、侵入回数。
# 1 つの種に通過が 2 つ以上あるときは、通過の順に ; でつなぐ（1 行 = 1 通過の表は、滞在時間の書き出しの staytime_passes.csv）
CSV_COLS = ["StayIn_s", "StayOut_s", "StayCensored", "Stay_s", "StayEntries"]


def csv_values(passes: list[dict], n_entries) -> list:
    """CSV_COLS の値。通過がなければ時刻の列は空、侵入回数を入れていなければ空"""
    def num(v):
        return "" if v is None else f"{v:.2f}"           # 秒は小数 2 桁（動画の長さ Duration_s と同じ書き方）
    ins = [num(x["start_sec"]) for x in passes]
    outs = [num(x["end_sec"]) for x in passes]
    durs = [num(round(x["end_sec"] - x["start_sec"], 2)) if (x["start_sec"] is not None and x["end_sec"] is not None) else "" for x in passes]
    return [";".join(ins), ";".join(outs), ";".join(str(int(x["censored"] or 0)) for x in passes), ";".join(durs), "" if n_entries is None else int(n_entries)]


def load_all(db: Database) -> dict[int, dict]:
    """手動計測を全部、対象の番号で引ける形で読む（CSV の書き出し用。対象ごとに引くと遅い）。{対象の番号: {entries, passes, no_entry}}"""
    out: dict[int, dict] = {}
    for r in db.q("SELECT item_id, no_entry, entries FROM stay"):
        try:
            ent = clean_entries(json.loads(r["entries"])) if r["entries"] else {}
        except (TypeError, ValueError):
            ent = {}
        out[r["item_id"]] = dict(entries=ent, passes=[], no_entry=bool(r["no_entry"]))
    for p in db.q("SELECT item_id, species, start_sec, end_sec, censored FROM stay_passes ORDER BY item_id, seq, id"):
        if p["item_id"] in out:
            out[p["item_id"]]["passes"].append(dict(species=p["species"], start_sec=p["start_sec"], end_sec=p["end_sec"], censored=int(p["censored"] or 0)))
    return out


def has_any(db: Database) -> bool:
    return db.q1("SELECT 1 FROM stay LIMIT 1") is not None


def get_stay(db: Database, item_id: int) -> dict | None:
    """この動画の手動計測。未計測なら None"""
    r = db.q1("SELECT * FROM stay WHERE item_id=?", (item_id,))
    if r is None:
        return None
    passes = [dict(pass_no=p["seq"], species=p["species"], start_sec=p["start_sec"], end_sec=p["end_sec"], censored=int(p["censored"] or 0), note=p["note"] or "")
              for p in db.q("SELECT * FROM stay_passes WHERE item_id=? ORDER BY seq, id", (item_id,))]
    try:
        entries = clean_entries(json.loads(r["entries"])) if r["entries"] else {}
    except (TypeError, ValueError):
        entries = {}
    return dict(item_id=item_id, no_entry=bool(r["no_entry"]), entries=entries, passes=passes, n_passes=int(r["n_passes"] or 0), total_sec=r["total_sec"] or 0.0, any_sec=r["any_sec"] or 0.0,
                n_censored=int(r["n_censored"] or 0), area_item_id=r["area_item_id"], measured_by=r["measured_by"] or "", measured_at=r["measured_at"] or "")


def _write_stay(c, item_id: int, passes: list[dict], entries: dict, area_item_id, by: str, at: str) -> dict:
    """計測をそのまま書く（保存と、ほかのプロジェクトへの写しの両方で使う）。通過も侵入回数もなければ、未計測に戻す"""
    c.execute("DELETE FROM stay_passes WHERE item_id=?", (item_id,))
    tot = totals(passes)
    if not passes and not entries:
        c.execute("DELETE FROM stay WHERE item_id=?", (item_id,))
        c.execute("UPDATE items SET stay_state=0, stay_sec=NULL, updated_at=? WHERE id=?", (now_iso(), item_id))
        return tot
    none = is_no_entry(passes, entries)
    c.execute("INSERT INTO stay(item_id, no_entry, entries, n_passes, total_sec, any_sec, n_censored, area_item_id, measured_by, measured_at) VALUES(?,?,?,?,?,?,?,?,?,?) "
              "ON CONFLICT(item_id) DO UPDATE SET no_entry=excluded.no_entry, entries=excluded.entries, n_passes=excluded.n_passes, total_sec=excluded.total_sec, any_sec=excluded.any_sec, "
              "n_censored=excluded.n_censored, area_item_id=excluded.area_item_id, measured_by=excluded.measured_by, measured_at=excluded.measured_at",
              (item_id, 1 if none else 0, json.dumps(entries, ensure_ascii=False) if entries else None, tot["n_passes"], tot["total_sec"], tot["any_sec"], tot["n_censored"], area_item_id, by or "", at))
    c.executemany("INSERT INTO stay_passes(item_id, seq, species, start_sec, end_sec, censored, note) VALUES(?,?,?,?,?,?,?)",
                  [(item_id, i, r["species"], r["start_sec"], r["end_sec"], r["censored"], r["note"]) for i, r in enumerate(passes, 1)])
    c.execute("UPDATE items SET stay_state=?, stay_sec=?, updated_at=? WHERE id=?", (2 if none else 1, 0.0 if none else tot["total_sec"], now_iso(), item_id))
    return tot


def save_stay(db: Database, item_id: int, body: dict, by: str) -> dict:
    """手動計測を保存する。body: passes=[{start_sec, end_sec, censored, species, note}], entries=侵入回数（数、または {種のコード: 数}。空 = 入れていない）, area_item_id。
    no_entry=True（前の画面の「侵入なし」）は、通過がなく侵入回数も来ていないときに、侵入回数 0 として読む。
    通過も侵入回数もなければ、記録を消して未計測に戻す。返り値は保存後の内容（未計測なら manual=None）"""
    it = db.q1("SELECT id, kind FROM items WHERE id=?", (item_id,))
    if it is None:
        raise KeyError(item_id)
    if it["kind"] != "video":
        raise ValueError(T("滞在時間は動画で測ります", "Staying time is measured on videos"))
    passes = clean_passes(body.get("passes"))
    entries = clean_entries(body.get("entries"))
    if not entries and not passes and body.get("no_entry"):
        entries = {"": 0}
    aid = body.get("area_item_id")
    try:
        aid = int(aid) if aid not in (None, "") else None
    except (TypeError, ValueError):
        aid = None
    with db.tx() as c:
        _write_stay(c, item_id, passes, entries, aid, by, now_iso())
    row = db.q1("SELECT stay_state, stay_sec FROM items WHERE id=?", (item_id,))
    return dict(manual=get_stay(db, item_id), stay_state=int(row["stay_state"] or 0), stay_sec=row["stay_sec"])


def item_stay(db: Database, item_id: int) -> dict:
    """画面が動画を開いたときに読むもの: 使う枠、手動計測、通過の種の候補"""
    if db.q1("SELECT 1 FROM items WHERE id=?", (item_id,)) is None:
        raise KeyError(item_id)
    return dict(area=area_for(db, item_id), manual=get_stay(db, item_id), species=measurable_species(db, item_id))


def copy_item(src: Database, sid: int, c, nid: int) -> None:
    """もとのプロジェクト（src）の対象 sid の枠と計測を、写した先の対象 nid に写す（c は写した先のトランザクション）"""
    a = src.q1("SELECT * FROM areas WHERE item_id=?", (sid,))
    if a is not None:
        c.execute("INSERT OR REPLACE INTO areas(item_id, polygon, t_sec, frame_index, width, height, status, note, saved_by, saved_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
                  (nid, a["polygon"], a["t_sec"], a["frame_index"], a["width"], a["height"], a["status"], a["note"], a["saved_by"], a["saved_at"]))
        c.execute("UPDATE items SET area_state=1 WHERE id=?", (nid,))
    s = src.q1("SELECT * FROM stay WHERE item_id=?", (sid,))
    if s is not None:
        passes = [dict(species=p["species"], start_sec=p["start_sec"], end_sec=p["end_sec"], censored=int(p["censored"] or 0), note=p["note"] or "")
                  for p in src.q("SELECT * FROM stay_passes WHERE item_id=? ORDER BY seq, id", (sid,))]
        try:
            ent = clean_entries(json.loads(s["entries"])) if s["entries"] else ({"": 0} if s["no_entry"] else {})
        except (TypeError, ValueError):
            ent = {}
        _write_stay(c, nid, passes, ent, None, s["measured_by"] or "", s["measured_at"] or now_iso())      # 有効範囲の対象の番号は写した先では別なので持ち越さない


# ---------- 判定の持ち寄り（merge.py）: 枠と計測も、判定のファイルに入れて持ち寄る ----------
def export_state(db: Database, item_id: int) -> dict:
    """この対象の有効範囲と手動計測（持ち寄りのファイルに入れる形）。どちらもなければ {}"""
    out: dict = {}
    a = db.q1("SELECT * FROM areas WHERE item_id=?", (item_id,))
    if a is not None:
        try:
            poly = json.loads(a["polygon"] or "[]")
        except (TypeError, ValueError):
            poly = []
        out["area"] = dict(polygon=poly, t_sec=a["t_sec"], frame_index=a["frame_index"], width=a["width"], height=a["height"], status=a["status"],
                           note=a["note"] or "", saved_by=a["saved_by"] or "", saved_at=a["saved_at"] or "")
    m = get_stay(db, item_id)
    if m is not None:
        out["stay"] = dict(no_entry=m["no_entry"], entries=m["entries"], measured_by=m["measured_by"], measured_at=m["measured_at"],
                           passes=[dict(species=p["species"], start_sec=p["start_sec"], end_sec=p["end_sec"], censored=p["censored"], note=p["note"]) for p in m["passes"]])
    return out


def import_state(c, item_id: int, e: dict) -> tuple[int, int]:
    """持ち寄りのファイルの 1 対象（e）の有効範囲と手動計測を取り込む（c は取り込む側のトランザクション）。
    こちらにないものは取り込む。両方にあるときは、保存・計測が新しい方を残す。返り値 = (取り込んだ有効範囲の数, 取り込んだ計測の数)"""
    na = ns = 0
    a = e.get("area")
    if isinstance(a, dict):
        try:
            poly = clean_polygon(a.get("polygon"))
        except ValueError:
            poly = None
        mine = c.execute("SELECT saved_at FROM areas WHERE item_id=?", (item_id,)).fetchone()
        if poly and (mine is None or str(a.get("saved_at") or "") > str(mine[0] or "")):
            c.execute("INSERT OR REPLACE INTO areas(item_id, polygon, t_sec, frame_index, width, height, status, note, saved_by, saved_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
                      (item_id, json.dumps(poly), _num(a.get("t_sec"), 0.0), a.get("frame_index") if isinstance(a.get("frame_index"), int) else None,
                       int(_num(a.get("width"), 0) or 0) or None, int(_num(a.get("height"), 0) or 0) or None, "manual", str(a.get("note") or "")[:500],
                       str(a.get("saved_by") or ""), str(a.get("saved_at") or now_iso())))
            c.execute("UPDATE items SET area_state=1 WHERE id=?", (item_id,))
            na = 1
    s = e.get("stay")
    if isinstance(s, dict):
        passes = clean_passes(s.get("passes"))
        entries = clean_entries(s.get("entries"))
        if not entries and not passes and s.get("no_entry"):
            entries = {"": 0}
        mine = c.execute("SELECT measured_at FROM stay WHERE item_id=?", (item_id,)).fetchone()
        if (passes or entries) and (mine is None or str(s.get("measured_at") or "") > str(mine[0] or "")):
            _write_stay(c, item_id, passes, entries, None, str(s.get("measured_by") or ""), str(s.get("measured_at") or now_iso()))
            ns = 1
    return na, ns


# ---------- 書き出し ----------
PASS_COLS = ["Season", "Station", "File", "DateTime", "DateTimeCorrected", "Species", "source", "rel_path", "video", "pass_no", "track_id",
             "start_sec", "end_sec", "censored", "duration_sec", "no_entry", "note", "measured_at", "measured_by"]
VIDEO_COLS = ["Season", "Station", "File", "DateTime", "DateTimeCorrected", "Species", "rel_path", "video", "n_entries", "manual_passes", "manual_stay_total", "manual_stay_any",
              "manual_censored", "no_entry", "measured_at", "measured_by", "area", "area_source", "Duration_s"]
AREA_COLS = ["Season", "Station", "File", "DateTime", "rel_path", "json", "status", "saved_at", "saved_by", "frame_index", "time_sec", "width", "height",
             "n_points", "area_px", "source", "image", "note", "polygon", "polygon_norm"]


def _frame_jpeg(src: str, kind: str, t_sec, fps, frame_index, dst: str, ffmpeg: str | None) -> bool:
    """枠を描いたフレームを JPEG で dst に書く。静止画はそのまま（JPEG でなければ JPEG に直す）。動画は ffmpeg、なければ OpenCV。書けたら True"""
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    tmp = dst + ".tmp.jpg"
    try:
        if kind == "image":
            if os.path.splitext(src)[1].lower() in (".jpg", ".jpeg"):
                shutil.copyfile(src, dst)
                return True
            from PIL import Image
            with Image.open(src) as im:
                im.convert("RGB").save(tmp, "JPEG", quality=95)
            os.replace(tmp, dst)
            return True
        t = float(t_sec or 0.0)
        if fps and frame_index is not None:
            t = max(0.0, (int(frame_index) - 0.25) / float(fps))       # コマの境目の少し手前から読む（ちょうどの時刻だと、丸めで次のコマになることがある）
        if ffmpeg:
            from .media import _run
            r = _run([ffmpeg, "-y", "-v", "error", "-nostdin", "-ss", f"{t:.4f}", "-i", src, "-frames:v", "1", "-q:v", "2", tmp], timeout=180)
            if r.returncode == 0 and os.path.isfile(tmp) and os.path.getsize(tmp) > 0:
                os.replace(tmp, dst)
                return True
        import cv2
        cap = cv2.VideoCapture(src)
        try:
            if frame_index:
                cap.set(cv2.CAP_PROP_POS_FRAMES, int(frame_index))
            ok, frame = cap.read()
        finally:
            cap.release()
        if ok:
            ok = bool(cv2.imwrite(tmp, frame, [cv2.IMWRITE_JPEG_QUALITY, 95]))
        if ok and os.path.isfile(tmp):
            os.replace(tmp, dst)
            return True
    except Exception as e:
        log.warning(T("有効範囲を描いたフレームを書き出せません %s: %s", "Cannot write the video frame of the effective area %s: %s"), src, e)
    finally:
        try:
            if os.path.isfile(tmp):
                os.remove(tmp)
        except OSError:
            pass
    return False


def _image_size(path: str):
    try:
        from PIL import Image
        with Image.open(path) as im:
            return im.size
    except Exception:
        return None


def _write_csv(path: str, cols: list[str], rows: list[dict]) -> None:
    tmp = path + ".tmp"
    with open(tmp, "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, fieldnames=cols, extrasaction="ignore", restval="")
        w.writeheader()
        w.writerows(rows)
    os.replace(tmp, path)


def export_areas(project, dest: str, ffmpeg: str | None = None, stills: bool = True) -> dict:
    """有効範囲の枠を全部書き出す: areas.csv（一覧。頂点も入る）と、areas/<フォルダ>/<名前>.json（areacheck の JSON と同じ形）、そのフレームの静止画（.jpg）"""
    db = project.db
    rows = db.q("SELECT a.*, s.name, s.rel_path, s.folder, s.kind, s.season, s.station, s.fps, s.n_frames, s.datetime, s.datetime_corrected "
                "FROM areas a JOIN items s ON s.id = a.item_id ORDER BY s.folder, s.name")
    out_rows, n_img, n_img_fail = [], 0, 0
    for r in rows:
        try:
            poly = json.loads(r["polygon"] or "[]")
        except (TypeError, ValueError):
            poly = []
        stem = os.path.splitext(r["name"])[0]
        base = f"{stem}_f{int(r['frame_index'] or 0):06d}" if r["kind"] == "video" else stem
        folder = (r["folder"] or "").strip("/")
        out_dir = os.path.join(dest, "areas", *[x for x in folder.split("/") if x])
        os.makedirs(out_dir, exist_ok=True)
        src = project.abs_path(r["rel_path"])
        w, h, image = r["width"], r["height"], ""
        if stills:
            jpg = os.path.join(out_dir, base + ".jpg")
            if os.path.isfile(src) and _frame_jpeg(src, r["kind"], r["t_sec"], r["fps"], r["frame_index"], jpg, ffmpeg):
                n_img += 1
                image = base + ".jpg"
                sz = _image_size(jpg)
                if sz:
                    w, h = sz                       # 画素の座標は、書き出した静止画の大きさに合わせる（画像と頂点が必ず合う）
            else:
                n_img_fail += 1
        pts = polygon_px(poly, w, h) if (w and h) else []
        source = dict(path=src.replace("\\", "/"), rel_path=r["rel_path"])
        if r["kind"] == "video":
            source.update(frame_index=r["frame_index"], n_frames=r["n_frames"], time_sec=r["t_sec"], fps=r["fps"])
        data = dict(image=image, width=w, height=h, status=r["status"] or "manual", polygon=pts, area_px=area_px(pts), polygon_norm=poly, source=source,
                    model=None, note=r["note"] or "", checked_by=r["saved_by"] or "", saved_at=r["saved_at"] or "", app="trapnote")
        jpath = os.path.join(out_dir, base + ".json")
        tmp = jpath + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=1)
        os.replace(tmp, jpath)
        out_rows.append(dict(Season=r["season"] or "", Station=r["station"] or "", File=r["name"], DateTime=r["datetime_corrected"] or r["datetime"] or "",
                             rel_path=folder, json=base + ".json", status=data["status"], saved_at=data["saved_at"], saved_by=data["checked_by"],
                             frame_index="" if r["frame_index"] is None else r["frame_index"], time_sec="" if r["t_sec"] is None else r["t_sec"],
                             width=w or "", height=h or "", n_points=len(poly), area_px=data["area_px"], source=r["rel_path"], image=image, note=data["note"],
                             polygon=";".join(f"{x:g},{y:g}" for x, y in pts), polygon_norm=";".join(f"{x:g},{y:g}" for x, y in poly)))
    from .export import season_tag
    path = os.path.join(dest, f"{season_tag(project)}areas.csv")
    _write_csv(path, AREA_COLS, out_rows)
    return dict(path=path, n=len(out_rows), images=n_img, image_failed=n_img_fail)


def export(project, dest: str, f: dict | None = None, include_unmeasured: bool = False, areas: bool = True, stills: bool = True, ffmpeg: str | None = None) -> dict:
    """dest（フォルダ）に staytime_passes.csv と staytime_videos.csv、areas=True なら areas.csv と areas/ を書く。
    f = 一覧と同じ絞り込み（どの動画を出すか）。include_unmeasured=True なら、未計測の動画も動画ごとの表に入れる（計測の列は空）。
    1 本に 2 種以上が付いている動画は、種ごとに 1 行（通過は、通過に付けた種の行に入る。種を付けていない通過は、はじめの種）"""
    from .judge import build_where, order_sql
    db = project.db
    dest = os.path.abspath(dest)
    os.makedirs(dest, exist_ok=True)
    sp = project.species.by_code()

    def label(code: str) -> str:
        return (sp.get(code) or {}).get("csv_label") or code

    where, p = build_where(dict(f or {}))
    _, order = order_sql("station", False)
    cond = "" if include_unmeasured else " AND items.stay_state != 0"
    items = [dict(r) for r in db.q(f"SELECT id, rel_path, name, folder, season, station, datetime, datetime_corrected, duration, stay_state FROM items "
                                   f"WHERE {where} AND items.kind = 'video'{cond} ORDER BY {order}", p)]
    prow, vrow = [], []
    aidx = AreaIndex(db)
    n_meas = n_none = n_pass = 0
    for it in items:
        iid = it["id"]
        base = dict(Season=it["season"] or "", Station=it["station"] or "", File=it["name"], DateTime=it["datetime"] or "",
                    DateTimeCorrected=it["datetime_corrected"] or it["datetime"] or "", rel_path=(it["folder"] or "").strip("/"), video=it["name"])
        codes = measurable_species(db, iid)
        ar = aidx.pick(it)
        dur = f"{it['duration']:.2f}" if it.get("duration") is not None else ""
        acols = dict(area=1 if ar else 0, area_source=ar["rel_path"] if ar else "", Duration_s=dur)
        m = get_stay(db, iid) if it["stay_state"] else None
        if m is None:                                     # 未計測（include_unmeasured のときだけ来る）: 計測の列は空
            vrow.append(dict(base, Species=";".join(label(c) for c in codes), **acols))
            continue
        n_meas += 1
        meta = dict(measured_at=m["measured_at"], measured_by=m["measured_by"])
        for code, mine, n_ent in split_by_species(m, codes):
            spn = label(code) if code else ""
            tot = totals(mine)
            none = (not mine) and n_ent == 0
            vrow.append(dict(base, Species=spn, n_entries="" if n_ent is None else n_ent, manual_passes=tot["n_passes"], manual_stay_total=tot["total_sec"], manual_stay_any=tot["any_sec"],
                             manual_censored=tot["n_censored"], no_entry=1 if none else 0, **meta, **acols))
            if none:                                      # その種は範囲に入らなかった（侵入回数 0）: 通過 0 の 1 行（areacheck と同じ）
                prow.append(dict(base, Species=spn, source="manual", pass_no=0, track_id="", start_sec="", end_sec="", censored="", duration_sec=0.0, no_entry=1,
                                 note="", **meta))
                continue
            for k, x in enumerate(mine, 1):
                a, b = x["start_sec"], x["end_sec"]
                prow.append(dict(base, Species=spn, source="manual", pass_no=k, track_id="", start_sec="" if a is None else a, end_sec="" if b is None else b,
                                 censored=x["censored"], duration_sec=round(b - a, 2) if (a is not None and b is not None) else "", no_entry=0, note=x["note"], **meta))
                n_pass += 1
        if m["no_entry"]:
            n_none += 1
    from .export import season_tag
    tag = season_tag(project)                             # ファイルの名前の前に、調査回の名前を付ける（いくつもの調査回の書き出しを 1 か所に集めても、重ならないように）
    p1, p2 = os.path.join(dest, f"{tag}staytime_passes.csv"), os.path.join(dest, f"{tag}staytime_videos.csv")
    _write_csv(p1, PASS_COLS, prow)
    _write_csv(p2, VIDEO_COLS, vrow)
    res = dict(dest=dest.replace("\\", "/"), passes=p1.replace("\\", "/"), videos=p2.replace("\\", "/"), n_videos=len(vrow), n_measured=n_meas, n_no_entry=n_none, n_passes=n_pass)
    if areas:
        res["areas"] = export_areas(project, dest, ffmpeg, stills)
    return res


def summary(db: Database) -> dict:
    """数（絞り込みの品書きに出す）: 計測済み、侵入なし、枠の数"""
    r = db.q1("SELECT SUM(stay_state=1), SUM(stay_state=2), SUM(area_state=1) FROM items NOT INDEXED WHERE missing=0")
    return dict(done=int(r[0] or 0), none=int(r[1] or 0), areas=int(r[2] or 0))
