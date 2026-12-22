"""有効範囲（手で描く多角形）と、滞在時間の手動計測（trapnote/stay.py。areacheck から移した機能。確認事項 175 回目、作り直しは 177 回目）

- 有効範囲: 頂点は 0〜1 の比で持つ。同じフォルダ（地点）の動画に使う。描き直すと、その地点の前のものと置き換わる（1 つの地点に 1 つ）。頂点だけ直すと、描いたコマはそのまま。
  持ち寄りなどでいくつもあれば、撮影の日時が近いもの。フォルダになければ、同じ地点・同じ調査回のもの
- 滞在時間: 通過ごとの侵入・退出・打ち切り。合計と、重なりを除いた長さ。侵入回数（入れていなければ空。0 だけなら「侵入なし」）。一覧の絞り込み
- 書き出し: 列の名前は areacheck の書き出しと同じ（侵入回数の n_entries を足した）。2 種が付いた動画は種ごとに 1 行
- 持ち寄り（merge）、動画ごと写す（cross.copy_ids の中の stay.copy_item）、古い data.sqlite（v13、v14）の移行
"""
from __future__ import annotations

import csv
import json
import os
import re
import sqlite3
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from trapnote import judge, merge, scan, stay  # noqa: E402
from trapnote.db import Database  # noqa: E402
from trapnote.project import Project  # noqa: E402

TRI = [[0.1, 0.9], [0.5, 0.2], [0.9, 0.9]]


def _project(tmp_path, name="season"):
    """地点 A: 有効範囲の動画 2 本（設置のときと回収のとき）と動物の動画 3 本、静止画 1 枚。地点 B: 動画 1 本。地点 C: 下のフォルダに分かれた動画"""
    from PIL import Image
    root = tmp_path / name
    files = ["S1/A/area_set.AVI", "S1/A/deer_early.AVI", "S1/A/deer_late.AVI", "S1/A/two.AVI", "S1/A/area_end.AVI", "S1/B/boar.AVI", "S1/C/100/x.AVI", "S1/C/101/y.AVI"]
    for rel in files:
        f = root / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(rel.encode() * 20)
    Image.new("RGB", (400, 200), (10, 120, 30)).save(str(root / "S1" / "A" / "still.JPG"), quality=90)
    p = Project(str(root / "TrapNote"), root=str(root), create=True)
    p.update_settings(dict(pattern="^{season}/{station}"))      # ルートから 1 段目が調査回、2 段目が地点（「地点のフォルダを選ぶ」が作る形）
    p.species.add_defaults()
    scan.register(p, scan.walk_media(str(root), p.setting("skip_names")))
    ids = {r["rel_path"].split("/", 1)[1]: r["id"] for r in p.db.q("SELECT id, rel_path FROM items")}
    dts = {"A/area_set.AVI": "2026/01/01 10:00:00", "A/deer_early.AVI": "2026/01/03 02:00:00", "A/deer_late.AVI": "2026/02/25 03:00:00", "A/two.AVI": "2026/01/20 04:00:00",
           "A/area_end.AVI": "2026/03/01 11:00:00", "B/boar.AVI": "2026/01/05 05:00:00", "C/100/x.AVI": "2026/01/06 05:00:00", "C/101/y.AVI": "2026/01/07 05:00:00", "A/still.JPG": "2026/01/01 10:05:00"}
    for k, dt in dts.items():
        p.db.x("UPDATE items SET datetime=?, width=1920, height=1080, fps=30.0, duration=20.0, n_frames=600 WHERE id=?", (dt, ids[k]))
    p.db.x("UPDATE items SET width=400, height=200, fps=NULL, duration=NULL, n_frames=NULL WHERE id=?", (ids["A/still.JPG"],))
    return p, ids


# ---------- 有効範囲 ----------
def test_polygon_is_cleaned():
    assert stay.clean_polygon([[0.1, 0.2], [0.1, 0.2], [1.4, -0.3], ["0.5", 0.9], [0.1, 0.2]]) == [[0.1, 0.2], [1.0, 0.0], [0.5, 0.9]]      # 重なりを除き、外は端に寄せ、閉じる点は落とす
    for bad in (None, [], [[0.1, 0.1], [0.2, 0.2]], [[0.1, 0.1], [0.2, 0.2], ["x", 1]], [[0.1], [0.2, 0.2], [0.3, 0.3]], "abc"):
        with pytest.raises(ValueError):
            stay.clean_polygon(bad)
    assert stay.polygon_px(TRI, 1920, 1080) == [[192.0, 972.0], [960.0, 216.0], [1728.0, 972.0]]
    assert stay.area_px([[0, 0], [10, 0], [10, 10], [0, 10]]) == 100


def test_area_is_used_for_the_videos_of_the_same_folder(tmp_path):
    p, ids = _project(tmp_path)
    db = p.db
    assert stay.area_for(db, ids["A/deer_early.AVI"]) is None
    r = stay.save_area(db, ids["A/area_set.AVI"], dict(polygon=TRI + [TRI[0]], t_sec=3.42, width=1280, height=720), "me")
    a = r["area"]
    assert a["own"] and a["polygon"] == TRI and a["saved_by"] == "me" and a["status"] == "manual"
    assert (a["width"], a["height"]) == (1920, 1080)                 # 元の動画の画素数（再生用に縮めた 1280 ではない）
    assert a["frame_index"] == 102 and a["t_sec"] == 3.42            # 表示していたコマ = その時刻を含むコマ（3.42 × 30 = 102.6 → 102）
    assert r["n_videos"] == 5                                         # 同じフォルダの動画の数（静止画は数えない）
    assert db.q1("SELECT area_state FROM items WHERE id=?", (ids["A/area_set.AVI"],))["area_state"] == 1
    for k in ("A/deer_early.AVI", "A/deer_late.AVI", "A/still.JPG"):
        u = stay.area_for(db, ids[k])
        assert u and not u["own"] and u["scope"] == "folder" and u["name"] == "area_set.AVI" and u["n_candidates"] == 1
    assert stay.area_for(db, ids["B/boar.AVI"]) is None               # ほかの地点には使わない
    # 回収のときの動画にも描くと、撮影の日時が近い方を使う
    stay.save_area(db, ids["A/area_end.AVI"], dict(polygon=[[0.2, 0.8], [0.5, 0.3], [0.8, 0.8]], t_sec=1.0), "me")
    assert stay.area_for(db, ids["A/deer_early.AVI"])["name"] == "area_set.AVI"
    late = stay.area_for(db, ids["A/deer_late.AVI"])
    assert late["name"] == "area_end.AVI" and late["n_candidates"] == 2
    # 日時が分からない動画は、最後に保存した方
    db.x("UPDATE items SET datetime=NULL WHERE id=?", (ids["A/two.AVI"],))
    assert stay.area_for(db, ids["A/two.AVI"])["name"] == "area_end.AVI"
    # 置き換えと、消す
    stay.save_area(db, ids["A/area_set.AVI"], dict(polygon=[[0.0, 1.0], [0.5, 0.0], [1.0, 1.0]], t_sec=0), "you")
    assert stay.get_area(db, ids["A/area_set.AVI"])["polygon"][1] == [0.5, 0.0] and db.scalar("SELECT COUNT(*) FROM areas") == 2
    d = stay.delete_area(db, ids["A/area_set.AVI"])
    assert d["deleted"] == 1 and d["area"]["name"] == "area_end.AVI"   # 消したあとは、同じフォルダの残りの有効範囲を使う
    assert db.q1("SELECT area_state FROM items WHERE id=?", (ids["A/area_set.AVI"],))["area_state"] == 0
    with pytest.raises(ValueError):
        stay.save_area(db, ids["A/area_set.AVI"], dict(polygon=[[0.1, 0.1], [0.2, 0.2]]), "me")
    with pytest.raises(KeyError):
        stay.save_area(db, 99999, dict(polygon=TRI), "me")


def test_redrawing_replaces_the_area_of_the_station(tmp_path):
    """1 つの地点に 1 つ: ほかの動画で描き直すと（replace）、その地点の前の有効範囲は消える。ほかの地点のものは、頼まれても消さない"""
    p, ids = _project(tmp_path)
    db = p.db
    stay.save_area(db, ids["A/area_set.AVI"], dict(polygon=TRI, t_sec=1.0), "me")
    stay.save_area(db, ids["B/boar.AVI"], dict(polygon=TRI, t_sec=0), "me")
    sq = [[0.2, 0.2], [0.8, 0.2], [0.8, 0.8], [0.2, 0.8]]
    r = stay.save_area(db, ids["A/deer_late.AVI"], dict(polygon=sq, t_sec=2.0, replace=ids["A/area_set.AVI"]), "me")
    assert r["replaced"] == ids["A/area_set.AVI"] and r["area"]["own"] and r["area"]["frame_index"] == 60
    assert stay.get_area(db, ids["A/area_set.AVI"]) is None
    assert db.q1("SELECT area_state FROM items WHERE id=?", (ids["A/area_set.AVI"],))["area_state"] == 0
    u = stay.area_for(db, ids["A/deer_early.AVI"])
    assert u["name"] == "deer_late.AVI" and u["polygon"] == sq and u["n_candidates"] == 1
    # ほかの地点（B）のものを replace に渡しても、消さない
    r = stay.save_area(db, ids["A/deer_late.AVI"], dict(polygon=sq, t_sec=2.0, replace=ids["B/boar.AVI"]), "me")
    assert r["replaced"] is None and stay.get_area(db, ids["B/boar.AVI"]) is not None
    assert stay.save_area(db, ids["A/deer_late.AVI"], dict(polygon=sq, replace="x"), "me")["replaced"] is None      # 読めない番号は、ないものとする
    # 地点のフォルダの下が分かれているとき（C/100、C/101）は、同じ地点・同じ調査回なら置き換える
    stay.save_area(db, ids["C/100/x.AVI"], dict(polygon=TRI, t_sec=0), "me")
    assert stay.save_area(db, ids["C/101/y.AVI"], dict(polygon=sq, t_sec=0, replace=ids["C/100/x.AVI"]), "me")["replaced"] == ids["C/100/x.AVI"]
    assert db.scalar("SELECT COUNT(*) FROM areas") == 3                # A、B、C に 1 つずつ


def test_editing_vertices_keeps_the_frame(tmp_path):
    """頂点を直しただけ（polygon_only）: 頂点だけが替わり、描いたコマ・画素数は、そのまま。まだ記録がなければ、ふつうに保存する"""
    p, ids = _project(tmp_path)
    db = p.db
    iid = ids["A/area_set.AVI"]
    stay.save_area(db, iid, dict(polygon=TRI, t_sec=3.42, note="first"), "me")
    sq = [[0.2, 0.2], [0.8, 0.2], [0.8, 0.8], [0.2, 0.8]]
    r = stay.save_area(db, iid, dict(polygon=sq, polygon_only=True, t_sec=9.0), "you")
    a = r["area"]
    assert a["polygon"] == sq and a["t_sec"] == 3.42 and a["frame_index"] == 102 and a["saved_by"] == "you" and r["replaced"] is None
    assert db.q1("SELECT note FROM areas WHERE item_id=?", (iid,))["note"] == "first"
    with pytest.raises(ValueError):
        stay.save_area(db, iid, dict(polygon=[[0.1, 0.1]], polygon_only=True), "me")
    r = stay.save_area(db, ids["B/boar.AVI"], dict(polygon=sq, polygon_only=True, t_sec=1.0), "me")      # 記録がない対象: ふつうの保存
    assert r["area"]["frame_index"] == 30 and db.q1("SELECT area_state FROM items WHERE id=?", (ids["B/boar.AVI"],))["area_state"] == 1


def test_area_falls_back_to_the_same_station(tmp_path):
    """地点のフォルダの下が分かれているとき（C/100、C/101）: 同じフォルダになければ、同じ地点・同じ調査回の有効範囲を使う"""
    p, ids = _project(tmp_path)
    db = p.db
    assert {r["station"] for r in db.q("SELECT station FROM items WHERE folder LIKE 'S1/C/%'")} == {"C"}
    stay.save_area(db, ids["C/100/x.AVI"], dict(polygon=TRI, t_sec=0), "me")
    u = stay.area_for(db, ids["C/101/y.AVI"])
    assert u and u["scope"] == "station" and u["name"] == "x.AVI"
    assert stay.area_for(db, ids["B/boar.AVI"]) is None
    assert judge.count_items(db, dict(stay="area")) == 1
    assert judge.count_items(db, dict(stay="noarea")) == 7           # 同じフォルダに有効範囲がない動画（C/100 の 1 本を除く動画 7 本。静止画は数えない）


def test_export_index_picks_the_same_area_as_the_screen(tmp_path):
    """書き出しは、有効範囲を一度に読んで引く（AreaIndex）。画面が動画ごとに引く area_for と、同じものを選ぶ"""
    p, ids = _project(tmp_path)
    db = p.db
    for k, poly in (("A/area_set.AVI", TRI), ("A/area_end.AVI", [[0.2, 0.8], [0.5, 0.3], [0.8, 0.8]]), ("C/100/x.AVI", TRI), ("A/two.AVI", TRI)):
        stay.save_area(db, ids[k], dict(polygon=poly, t_sec=0), "me")
    db.x("UPDATE items SET datetime=NULL WHERE id=?", (ids["A/deer_late.AVI"],))
    idx = stay.AreaIndex(db)
    for r in db.q("SELECT id, folder, station, season, datetime, datetime_corrected FROM items"):
        a, b = stay.area_for(db, r["id"]), idx.pick(dict(r))
        assert (a["rel_path"] if a else None) == (b["rel_path"] if b else None), r["id"]
    assert idx.pick(dict(db.q1("SELECT id, folder, station, season, datetime, datetime_corrected FROM items WHERE id=?", (ids["B/boar.AVI"],)))) is None


def test_deleting_the_item_removes_its_area_and_measurement(tmp_path):
    p, ids = _project(tmp_path)
    db = p.db
    stay.save_area(db, ids["A/area_set.AVI"], dict(polygon=TRI, t_sec=0), "me")
    stay.save_stay(db, ids["A/area_set.AVI"], dict(passes=[dict(start_sec=1, end_sec=2)]), "me")
    db.x("DELETE FROM items WHERE id=?", (ids["A/area_set.AVI"],))
    assert db.scalar("SELECT COUNT(*) FROM areas") == 0 and db.scalar("SELECT COUNT(*) FROM stay") == 0 and db.scalar("SELECT COUNT(*) FROM stay_passes") == 0


# ---------- 滞在時間 ----------
def test_manual_measurement_is_saved_with_totals(tmp_path):
    p, ids = _project(tmp_path)
    db = p.db
    iid = ids["A/deer_early.AVI"]
    assert stay.get_stay(db, iid) is None and stay.item_stay(db, iid) == dict(area=None, manual=None, species=[])
    r = stay.save_stay(db, iid, dict(passes=[dict(start_sec=1.234, end_sec="4.5", censored=0), dict(start_sec=None, end_sec=None),       # 空の行は捨てる
                                             dict(start_sec=3, end_sec=6.256, censored=1, note="x" * 300), dict(start_sec=8, end_sec=None)]), "me")
    m = r["manual"]
    assert [(x["pass_no"], x["start_sec"], x["end_sec"], x["censored"]) for x in m["passes"]] == [(1, 1.23, 4.5, 0), (2, 3.0, 6.26, 1), (3, 8.0, None, 0)]
    assert len(m["passes"][1]["note"]) == 200
    assert m["n_passes"] == 3 and m["total_sec"] == 6.53 and m["any_sec"] == 5.03 and m["n_censored"] == 1 and not m["no_entry"]      # 合計 3.27 + 3.26、重なりを除くと 1.23〜6.26
    assert m["measured_by"] == "me" and m["measured_at"]
    assert (r["stay_state"], r["stay_sec"]) == (1, 6.53)
    # 侵入なし（通過があるときは、侵入なしにはならない）
    assert stay.save_stay(db, iid, dict(passes=[dict(start_sec=1, end_sec=2)], no_entry=True), "me")["manual"]["no_entry"] is False
    r = stay.save_stay(db, ids["A/deer_late.AVI"], dict(passes=[], no_entry=True), "me")
    assert r["manual"]["no_entry"] and r["manual"]["n_passes"] == 0 and (r["stay_state"], r["stay_sec"]) == (2, 0.0)
    # 絞り込み
    f = lambda v: judge.count_items(db, dict(stay=v))                 # noqa: E731
    assert (f("done"), f("passes"), f("none"), f("todo")) == (2, 1, 1, 6)      # 動画 8 本のうち 2 本が計測済み（静止画は「未計測の動画」に入らない）
    assert judge.facets(db)["stay"] == dict(done=1, none=1, areas=0)
    rows = {r["name"]: r for r in judge.list_items(db, {}, "name", False, 0, 50)}
    assert (rows["deer_early.AVI"]["stay_state"], rows["deer_early.AVI"]["stay_sec"]) == (1, 1.0) and rows["deer_late.AVI"]["stay_state"] == 2
    # 入力を消すと、未計測に戻る
    r = stay.save_stay(db, iid, dict(passes=[]), "me")
    assert r["manual"] is None and r["stay_state"] == 0 and stay.get_stay(db, iid) is None and db.scalar("SELECT COUNT(*) FROM stay_passes WHERE item_id=?", (iid,)) == 0
    with pytest.raises(ValueError):
        stay.save_stay(db, ids["A/still.JPG"], dict(no_entry=True), "me")          # 静止画では測らない


def test_number_of_entries(tmp_path):
    """侵入回数: 入れていなければ空（{}）。数 1 つなら、その動画の種のもの（""）。種ごとにも持てる。通過がなく 0 だけなら「侵入なし」"""
    p, ids = _project(tmp_path)
    db = p.db
    iid = ids["A/deer_early.AVI"]
    assert stay.clean_entries(None) == {} and stay.clean_entries("") == {} and stay.clean_entries("x") == {}
    assert stay.clean_entries(2) == {"": 2} and stay.clean_entries("3") == {"": 3} and stay.clean_entries(0) == {"": 0}
    assert stay.clean_entries({"Deer": "2", "boar": None, "": 1.4, "bad": -1}) == {"deer": 2, "": 1, "bad": 0}      # 読めないものは入れない。負の数は 0
    # 通過だけ（侵入回数は入れていない）
    m = stay.save_stay(db, iid, dict(passes=[dict(start_sec=1, end_sec=2)]), "me")["manual"]
    assert m["entries"] == {} and not m["no_entry"]
    # 通過と侵入回数（通過の数と違ってもよい。人が直した値を、そのまま持つ）
    r = stay.save_stay(db, iid, dict(passes=[dict(start_sec=1, end_sec=2)], entries=3), "me")
    assert r["manual"]["entries"] == {"": 3} and (r["stay_state"], r["stay_sec"]) == (1, 1.0)
    # 侵入回数だけ（通過の秒は測っていない）: 計測済み。侵入なしではない
    r = stay.save_stay(db, iid, dict(passes=[], entries=2), "me")
    assert r["manual"]["entries"] == {"": 2} and r["manual"]["n_passes"] == 0 and not r["manual"]["no_entry"] and (r["stay_state"], r["stay_sec"]) == (1, 0.0)
    assert judge.count_items(db, dict(stay="done")) == 1 and judge.count_items(db, dict(stay="none")) == 0
    # 0 だけ: 侵入なし。前の画面の no_entry=True も同じ
    r = stay.save_stay(db, iid, dict(passes=[], entries=0), "me")
    assert r["manual"]["no_entry"] and r["manual"]["entries"] == {"": 0} and r["stay_state"] == 2
    assert stay.save_stay(db, iid, dict(no_entry=True), "me")["manual"]["entries"] == {"": 0}
    # 種ごと。どれも 0 なら侵入なし、1 つでも入っていれば計測済み
    r = stay.save_stay(db, iid, dict(passes=[], entries=dict(deer=0, boar=0)), "me")
    assert r["manual"]["no_entry"] and r["stay_state"] == 2
    r = stay.save_stay(db, iid, dict(passes=[dict(start_sec=1, end_sec=4, species="deer")], entries=dict(deer=1, boar=0)), "me")
    assert r["manual"]["entries"] == dict(deer=1, boar=0) and not r["manual"]["no_entry"] and r["stay_state"] == 1
    # 空に戻すと（通過もなければ）未計測
    r = stay.save_stay(db, iid, dict(passes=[], entries={}), "me")
    assert r["manual"] is None and r["stay_state"] == 0


def test_union_length():
    assert stay.union_len([(1, 3), (2, 5), (7, 8), (None, 2), (9, 9)]) == 5.0
    assert stay.union_len([]) == 0.0


# ---------- 書き出し ----------
def _read(path):
    with open(path, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def test_export_writes_passes_videos_and_areas(tmp_path):
    p, ids = _project(tmp_path)
    db = p.db
    judge.save(db, ids["A/deer_early.AVI"], dict(species=["deer"]), "me")
    judge.save(db, ids["A/two.AVI"], dict(species=["deer", "boar"]), "me")
    judge.save(db, ids["A/deer_late.AVI"], dict(species=["deer"]), "me")
    judge.save(db, ids["A/area_set.AVI"], dict(species=["area"]), "me")
    stay.save_area(db, ids["A/still.JPG"], dict(polygon=TRI), "me")                 # 静止画に描いた有効範囲（静止画なので、ffmpeg がなくても書き出せる）
    assert stay.get_area(db, ids["A/still.JPG"])["frame_index"] is None
    stay.save_stay(db, ids["A/deer_early.AVI"], dict(passes=[dict(start_sec=1, end_sec=4.5), dict(start_sec=6, end_sec=7, censored=1)], entries=3), "me")      # 侵入回数は、人が直した 3
    stay.save_stay(db, ids["A/two.AVI"], dict(passes=[dict(start_sec=2, end_sec=3, species="boar"), dict(start_sec=5, end_sec=9)], entries=dict(boar=1)), "me")      # 種を付けない通過は、はじめの種（deer）。deer の侵入回数は入れていない
    stay.save_stay(db, ids["A/deer_late.AVI"], dict(entries=0), "me")
    assert stay.measurable_species(db, ids["A/two.AVI"]) == ["deer", "boar"] and stay.measurable_species(db, ids["A/area_set.AVI"]) == []
    dest = str(tmp_path / "out")
    r = stay.export(p, dest, {})
    assert (r["n_videos"], r["n_measured"], r["n_no_entry"], r["n_passes"]) == (4, 3, 1, 4)
    sp = p.species.by_code()
    deer, boar = sp["deer"]["csv_label"], sp["boar"]["csv_label"]
    passes = _read(r["passes"])
    assert list(passes[0].keys()) == stay.PASS_COLS
    got = [(x["File"], x["Species"], x["pass_no"], x["start_sec"], x["end_sec"], x["censored"], x["duration_sec"], x["no_entry"]) for x in passes]
    assert got == [("deer_early.AVI", deer, "1", "1.0", "4.5", "0", "3.5", "0"), ("deer_early.AVI", deer, "2", "6.0", "7.0", "1", "1.0", "0"),
                   ("two.AVI", deer, "1", "5.0", "9.0", "0", "4.0", "0"), ("two.AVI", boar, "1", "2.0", "3.0", "0", "1.0", "0"),
                   ("deer_late.AVI", deer, "0", "", "", "", "0.0", "1")]
    assert all(x["source"] == "manual" and x["Season"] == "S1" and x["Station"] == "A" and x["rel_path"] == "S1/A" and x["video"] == x["File"] and x["measured_by"] == "me" for x in passes)
    videos = _read(r["videos"])
    assert list(videos[0].keys()) == stay.VIDEO_COLS
    assert stay.VIDEO_COLS.index("n_entries") == stay.VIDEO_COLS.index("manual_passes") - 1
    got = [(x["File"], x["Species"], x["n_entries"], x["manual_passes"], x["manual_stay_total"], x["manual_stay_any"], x["manual_censored"], x["no_entry"], x["area"], x["area_source"]) for x in videos]
    assert got == [("deer_early.AVI", deer, "3", "2", "4.5", "4.5", "1", "0", "1", "S1/A/still.JPG"), ("two.AVI", deer, "", "1", "4.0", "4.0", "0", "0", "1", "S1/A/still.JPG"),
                   ("two.AVI", boar, "1", "1", "1.0", "1.0", "0", "0", "1", "S1/A/still.JPG"), ("deer_late.AVI", deer, "0", "0", "0.0", "0.0", "0", "1", "1", "S1/A/still.JPG")]
    # 未計測の動画も入れると、計測の列が空の行が加わる（有効範囲の動画は種の列が空）
    r2 = stay.export(p, dest, {}, include_unmeasured=True, areas=False)
    v2 = _read(r2["videos"])
    assert len(v2) == 4 + 5 and "areas" not in r2
    blank = next(x for x in v2 if x["File"] == "boar.AVI")
    assert blank["manual_passes"] == "" and blank["n_entries"] == "" and blank["no_entry"] == "" and blank["area"] == "0"
    # 2 種のうち 1 種は範囲に入らなかった（侵入回数 0）: その種は「侵入なし」の 1 行。もう 1 種の通過は、そのまま
    stay.save_stay(db, ids["A/two.AVI"], dict(passes=[dict(start_sec=5, end_sec=9, species="deer")], entries=dict(deer=1, boar=0)), "me")
    r3 = stay.export(p, str(tmp_path / "out3"), dict(text="two"), areas=False)
    assert [(x["Species"], x["n_entries"], x["manual_passes"], x["no_entry"]) for x in _read(r3["videos"])] == [(deer, "1", "1", "0"), (boar, "0", "0", "1")]
    assert [(x["Species"], x["pass_no"], x["no_entry"]) for x in _read(r3["passes"])] == [(deer, "1", "0"), (boar, "0", "1")]
    assert r3["n_no_entry"] == 0                                       # 動画としては、侵入なしではない
    # 侵入回数だけを入れた動画（秒は測っていない）: 動画ごとの表に出る。通過ごとの表には行がない
    stay.save_stay(db, ids["A/two.AVI"], dict(passes=[], entries=dict(deer=2)), "me")
    r4 = stay.export(p, str(tmp_path / "out4"), dict(text="two"), areas=False)
    assert [(x["Species"], x["n_entries"], x["manual_passes"], x["no_entry"]) for x in _read(r4["videos"])] == [(deer, "2", "0", "0"), (boar, "", "0", "0")]
    assert _read(r4["passes"]) == []
    # 絞り込み（地点）に従う
    assert stay.export(p, str(tmp_path / "out_b"), dict(station="B"))["n_videos"] == 0
    # 有効範囲: 一覧と、areacheck と同じ形の JSON、静止画
    a = r["areas"]
    assert (a["n"], a["images"], a["image_failed"]) == (1, 1, 0)
    row = _read(a["path"])[0]
    assert list(row.keys()) == stay.AREA_COLS
    assert (row["File"], row["rel_path"], row["json"], row["image"], row["width"], row["height"], row["n_points"], row["source"]) == ("still.JPG", "S1/A", "still.json", "still.jpg", "400", "200", "3", "S1/A/still.JPG")
    assert row["polygon"] == "40,180;200,40;360,180" and row["polygon_norm"] == "0.1,0.9;0.5,0.2;0.9,0.9"
    with open(os.path.join(dest, "areas", "S1", "A", "still.json"), encoding="utf-8") as fh:
        d = json.load(fh)
    assert d["polygon"] == [[40.0, 180.0], [200.0, 40.0], [360.0, 180.0]] and (d["width"], d["height"]) == (400, 200) and d["status"] == "manual"
    assert d["image"] == "still.jpg" and d["area_px"] == 22400 and d["checked_by"] == "me" and d["source"]["rel_path"] == "S1/A/still.JPG"
    assert {"image", "width", "height", "status", "polygon", "area_px", "source", "model", "note", "checked_by", "saved_at"} <= set(d)      # areacheck の JSON の項目
    from PIL import Image
    with Image.open(os.path.join(dest, "areas", "S1", "A", "still.jpg")) as im:
        assert im.size == (400, 200)


def test_main_csv_carries_the_staying_time(tmp_path):
    """ふつうの CSV の書き出し（export.export_csv）の終わりに、滞在時間の列が入る（侵入・退出・打ち切り・滞在・侵入回数）。
    手動計測のないプロジェクトの CSV は、これまでと同じ列のまま"""
    from trapnote import export
    p, ids = _project(tmp_path)
    db = p.db
    path = str(tmp_path / "out.csv")
    export.export_csv(p, path, {})
    head0 = list(_read(path)[0].keys())
    assert not (set(stay.CSV_COLS) & set(head0))                         # 計測がなければ、列は足さない
    export.export_csv(p, path, {}, stay_cols=True)                       # 「滞在時間」を出して使っている人の CSV には、計測がなくても入れる（列をそろえる）
    assert list(_read(path)[0].keys()) == head0 + stay.CSV_COLS and all(r[c] == "" for r in _read(path) for c in stay.CSV_COLS)
    judge.save(db, ids["A/deer_early.AVI"], dict(species=["deer"]), "me")
    judge.save(db, ids["A/two.AVI"], dict(species=["deer", "boar"]), "me")
    judge.save(db, ids["A/deer_late.AVI"], dict(species=["deer"]), "me")
    judge.save(db, ids["A/area_set.AVI"], dict(species=["empty"]), "me")
    judge.save(db, ids["B/boar.AVI"], dict(species=["boar"]), "me")
    stay.save_stay(db, ids["A/deer_early.AVI"], dict(passes=[dict(start_sec=0, end_sec=3.814, censored=1)], entries=1), "me")              # 1 通過、打ち切り
    stay.save_stay(db, ids["A/two.AVI"], dict(passes=[dict(start_sec=2, end_sec=3, species="boar"), dict(start_sec=5, end_sec=9), dict(start_sec=12, end_sec=None, censored=1)],
                                              entries=dict(deer=2)), "me")                                                             # 2 種。種を付けない通過は、はじめの種（deer）
    stay.save_stay(db, ids["A/deer_late.AVI"], dict(entries=0), "me")                                                                  # 侵入なし
    stay.save_stay(db, ids["A/area_set.AVI"], dict(passes=[dict(start_sec=1, end_sec=2)]), "me")                                       # 通過の種になる種が付いていない（動物なし）
    stay.save_stay(db, ids["C/100/x.AVI"], dict(passes=[dict(start_sec=7.15, end_sec=None)], entries=1), "me")                          # 未判定の動画
    stay.save_stay(db, ids["B/boar.AVI"], dict(passes=[], entries=2), "me")                                                            # 侵入回数だけ
    export.export_csv(p, path, {})
    rows = _read(path)
    assert list(rows[0].keys()) == head0 + stay.CSV_COLS                 # もとの列は、そのまま。終わりに足す
    sp = p.species.by_code()
    got = {(r["File"], r["Species"]): tuple(r[c] for c in stay.CSV_COLS) for r in rows}
    deer, boar, empty = sp["deer"]["csv_label"], sp["boar"]["csv_label"], sp["empty"]["csv_label"]
    assert got[("deer_early.AVI", deer)] == ("0.00", "3.81", "1", "3.81", "1")
    assert got[("two.AVI", deer)] == ("5.00;12.00", "9.00;", "0;1", "4.00;", "2")          # 通過が 2 つ: 順に ; でつなぐ。退出のない通過は空
    assert got[("two.AVI", boar)] == ("2.00", "3.00", "0", "1.00", "")                      # 侵入回数を入れていない種は空
    assert got[("deer_late.AVI", deer)] == ("", "", "", "", "0")                             # 侵入なし
    assert got[("area_set.AVI", empty)] == ("1.00", "2.00", "0", "1.00", "")                # 動物なしだけの動画: その行に入れる（捨てない）
    assert got[("x.AVI", "")] == ("7.15", "", "0", "", "1")                                  # 未判定の動画: 種が空の行に入れる
    assert got[("boar.AVI", boar)] == ("", "", "", "", "2")
    assert got[("deer_early.AVI", deer)] != got[("area_end.AVI", "")] == ("", "", "", "", "")  # 測っていない動画は空
    assert sum(1 for r in rows if any(r[c] != "" for c in stay.CSV_COLS)) == 7
    # 測ったあとで種を変えた: いまは付いていない種の通過と侵入回数は、はじめの種に寄せる（捨てない）
    judge.save(db, ids["A/two.AVI"], dict(species=["deer"]), "me")
    export.export_csv(p, path, {})
    got = {(r["File"], r["Species"]): tuple(r[c] for c in stay.CSV_COLS) for r in _read(path)}
    assert got[("two.AVI", deer)] == ("2.00;5.00;12.00", "3.00;9.00;", "0;0;1", "1.00;4.00;", "2")
    r = stay.export(p, str(tmp_path / "out_sp"), dict(text="two"), areas=False)
    assert [(x["Species"], x["n_entries"], x["manual_passes"]) for x in _read(r["videos"])] == [(deer, "2", "3")]
    # 確定を済ませたものだけ、で書き出しても同じ列
    export.export_csv(p, path, {}, include_unjudged=False)
    rows = _read(path)
    assert list(rows[0].keys()) == head0 + stay.CSV_COLS and ("x.AVI", "") not in {(r["File"], r["Species"]) for r in rows}
    from trapnote.fields import RESERVED_KEYS
    assert set(stay.CSV_COLS) <= set(RESERVED_KEYS)                      # 追加項目のキーに使えない名前（列が重ならないように）


def test_export_file_names_carry_the_season(tmp_path):
    """書き出すファイルの名前の前に、調査回の名前を付ける。調査回がいくつもあれば、プロジェクトの名前。ファイルの名前に使えない文字は _ に"""
    from trapnote import export
    p, ids = _project(tmp_path)
    assert export.season_tag(p) == "S1_"
    stay.save_area(p.db, ids["A/still.JPG"], dict(polygon=TRI), "me")
    stay.save_stay(p.db, ids["A/deer_early.AVI"], dict(passes=[dict(start_sec=1, end_sec=2)]), "me")
    r = stay.export(p, str(tmp_path / "out"), {})
    assert (os.path.basename(r["passes"]), os.path.basename(r["videos"]), os.path.basename(r["areas"]["path"])) == ("S1_staytime_passes.csv", "S1_staytime_videos.csv", "S1_areas.csv")
    assert sorted(os.listdir(str(tmp_path / "out"))) == ["S1_areas.csv", "S1_staytime_passes.csv", "S1_staytime_videos.csv", "areas"]
    p.db.x("UPDATE items SET season=? WHERE id=?", ("2026 夏/A:1", ids["B/boar.AVI"]))
    assert p.name == "season" and export.season_tag(p) == "season_"      # 調査回が 2 つ: プロジェクトの名前
    p.db.x("UPDATE items SET season=?", ("2026 夏/A:1*",))
    assert export.season_tag(p) == "2026_夏_A_1_"                         # 空白と、ファイルの名前に使えない文字は _ に（日本語は、そのまま）
    p.db.x("UPDATE items SET season=NULL")
    assert export.season_tag(p) == "season_"                             # 調査回がなければ、プロジェクトの名前


def test_export_of_a_video_area_without_the_video_still_writes_the_json(tmp_path):
    """動画のフレームを取り出せないとき（ここでは、動画が中身のないファイル）も、一覧と JSON は書く。静止画は「書けなかった」と数える"""
    p, ids = _project(tmp_path)
    stay.save_area(p.db, ids["A/area_set.AVI"], dict(polygon=TRI, t_sec=2.0), "me")
    a = stay.export_areas(p, str(tmp_path / "out"), None)
    assert (a["n"], a["images"], a["image_failed"]) == (1, 0, 1)
    row = _read(a["path"])[0]
    assert row["json"] == "area_set_f000060.json" and row["image"] == "" and row["frame_index"] == "60" and row["polygon"] == "192,972;960,216;1728,972"
    with open(os.path.join(str(tmp_path / "out"), "areas", "S1", "A", "area_set_f000060.json"), encoding="utf-8") as fh:
        d = json.load(fh)
    assert d["source"]["frame_index"] == 60 and d["source"]["fps"] == 30.0 and d["width"] == 1920


# ---------- 持ち寄りと、動画ごと写す ----------
def test_merge_carries_areas_and_measurements(tmp_path):
    a, ia = _project(tmp_path, "mine")
    b, ib = _project(tmp_path, "theirs")
    stay.save_area(b.db, ib["A/area_set.AVI"], dict(polygon=TRI, t_sec=1.5), "you")
    stay.save_stay(b.db, ib["A/deer_early.AVI"], dict(passes=[dict(start_sec=1, end_sec=2.5, censored=1)], entries=2), "you")
    stay.save_stay(b.db, ib["A/deer_late.AVI"], dict(no_entry=True), "you")
    stay.save_stay(a.db, ia["A/deer_late.AVI"], dict(passes=[dict(start_sec=4, end_sec=5)]), "me")      # こちらにもある（あとで測った方を残す）
    a.db.x("UPDATE stay SET measured_at='2099-01-01T00:00:00+09:00' WHERE item_id=?", (ia["A/deer_late.AVI"],))
    path = merge.export_judgements(b, str(tmp_path / "j.json"), "you")["path"]
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    by_rel = {e["rel_path"]: e for e in data["items"]}
    assert set(by_rel) == {"S1/A/area_set.AVI", "S1/A/deer_early.AVI", "S1/A/deer_late.AVI"}          # 判定がなくても、有効範囲か計測があれば入る
    assert by_rel["S1/A/area_set.AVI"]["area"]["polygon"] == TRI and by_rel["S1/A/deer_late.AVI"]["stay"]["no_entry"] is True
    r = merge.import_judgements(a, path, "me")
    assert (r["areas"], r["stay"]) == (1, 1)
    got = stay.get_area(a.db, ia["A/area_set.AVI"])
    assert got["polygon"] == TRI and got["saved_by"] == "you" and got["frame_index"] == 45
    m = stay.get_stay(a.db, ia["A/deer_early.AVI"])
    assert m["passes"][0]["end_sec"] == 2.5 and m["n_censored"] == 1 and m["measured_by"] == "you" and m["entries"] == {"": 2}
    assert a.db.q1("SELECT stay_state, stay_sec, area_state FROM items WHERE id=?", (ia["A/deer_early.AVI"],))["stay_sec"] == 1.5
    assert stay.get_stay(a.db, ia["A/deer_late.AVI"])["n_passes"] == 1                                   # こちらの方が新しいので、そのまま
    assert merge.import_judgements(a, path, "me")["stay"] == 0                                          # もう一度取り込んでも、同じものは入れ直さない
    # 侵入回数だけの記録（通過なし）も持ち寄れる。前の版のファイル（no_entry だけで entries がない）は、侵入回数 0 として読む
    with a.db.tx() as c:
        assert stay.import_state(c, ia["B/boar.AVI"], dict(stay=dict(passes=[], entries={"": 4}, measured_at="2026-12-01T00:00:00+09:00"))) == (0, 1)
        assert stay.import_state(c, ia["A/two.AVI"], dict(stay=dict(passes=[], no_entry=True, measured_at="2026-12-01T00:00:00+09:00"))) == (0, 1)
        assert stay.import_state(c, ia["C/100/x.AVI"], dict(stay=dict(passes=[], measured_at="2026-12-01T00:00:00+09:00"))) == (0, 0)      # 何もない記録は入れない
    assert stay.get_stay(a.db, ia["B/boar.AVI"])["entries"] == {"": 4} and stay.get_stay(a.db, ia["A/two.AVI"])["no_entry"]


def test_copy_item_carries_both(tmp_path):
    a, ia = _project(tmp_path, "src")
    b, ib = _project(tmp_path, "dst")
    stay.save_area(a.db, ia["A/area_set.AVI"], dict(polygon=TRI, t_sec=1.0), "me")
    stay.save_stay(a.db, ia["A/area_set.AVI"], dict(passes=[dict(start_sec=1, end_sec=3, species="deer")], entries=dict(deer=2)), "me")
    with b.db.tx() as c:
        stay.copy_item(a.db, ia["A/area_set.AVI"], c, ib["B/boar.AVI"])
        stay.copy_item(a.db, ia["A/deer_early.AVI"], c, ib["A/deer_early.AVI"])       # 何もない対象は、何も写さない
    assert stay.get_area(b.db, ib["B/boar.AVI"])["polygon"] == TRI
    m = stay.get_stay(b.db, ib["B/boar.AVI"])
    assert m["total_sec"] == 2.0 and m["passes"][0]["species"] == "deer" and m["entries"] == dict(deer=2)
    r = b.db.q1("SELECT stay_state, stay_sec, area_state FROM items WHERE id=?", (ib["B/boar.AVI"],))
    assert (r["stay_state"], r["stay_sec"], r["area_state"]) == (1, 2.0, 1)
    assert stay.get_stay(b.db, ib["A/deer_early.AVI"]) is None
    from trapnote.cross import ITEM_COPY_SKIP
    assert {"stay_state", "stay_sec", "area_state"} <= ITEM_COPY_SKIP          # 要約の列だけが先に写って、中身のない「計測済み」にならないように


# ---------- 古い data.sqlite ----------
def test_open_v13_database(tmp_path):
    """v13（有効範囲と滞在時間の前）の data.sqlite を開くと、列と表が足される。もとの行は残る"""
    path = str(tmp_path / "data.sqlite")
    c = sqlite3.connect(path)
    c.executescript("""
    CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);
    INSERT INTO meta VALUES ('schema_version', '13');
    CREATE TABLE items (id INTEGER PRIMARY KEY, rel_path TEXT NOT NULL UNIQUE, rel_key TEXT NOT NULL UNIQUE, name TEXT NOT NULL, kind TEXT NOT NULL, folder TEXT NOT NULL,
      size INTEGER, mtime REAL, season TEXT, station TEXT, pattern_json TEXT, duration REAL, width INTEGER, height INTEGER, fps REAL, n_frames INTEGER, vcodec TEXT, acodec TEXT, container TEXT,
      datetime TEXT, datetime_source TEXT, meta_state INTEGER NOT NULL DEFAULT 0, meta_error TEXT, missing INTEGER NOT NULL DEFAULT 0, status TEXT NOT NULL DEFAULT 'new',
      verified_by TEXT, verified_at TEXT, assignee TEXT, note TEXT, det_state INTEGER NOT NULL DEFAULT 0, det_json TEXT, cls_state INTEGER NOT NULL DEFAULT 0, cls_json TEXT, flag TEXT,
      orig_rel_path TEXT, orig_size INTEGER, archived_at TEXT, favorite INTEGER NOT NULL DEFAULT 0, datetime_corrected TEXT, time_offset_sec INTEGER, time_note TEXT, auto_json TEXT, agree INTEGER,
      recheck INTEGER NOT NULL DEFAULT 0, train_exclude INTEGER NOT NULL DEFAULT 0, crop_excl TEXT, crop_anchor TEXT, n_boxes INTEGER NOT NULL DEFAULT 0,
      src_dir TEXT, src_id INTEGER, src_rel TEXT, batch TEXT, imported_at TEXT, src_updated_at TEXT, src_sig TEXT, updated_at TEXT);
    INSERT INTO items(rel_path, rel_key, name, kind, folder, status) VALUES ('A/x.AVI', 'a/x.avi', 'x.AVI', 'video', 'A', 'verified');
    """)
    c.commit(); c.close()
    db = Database(path)
    from trapnote import SCHEMA_VERSION
    assert SCHEMA_VERSION >= 15 and db.get_meta("schema_version") == str(SCHEMA_VERSION)
    assert "entries" in {r["name"] for r in db.q("PRAGMA table_info(stay)")}
    cols = {r["name"] for r in db.q("PRAGMA table_info(items)")}
    assert {"stay_state", "stay_sec", "area_state"} <= cols
    r = db.q1("SELECT * FROM items")
    assert (r["name"], r["status"], r["stay_state"], r["stay_sec"], r["area_state"]) == ("x.AVI", "verified", 0, None, 0)
    assert {"areas", "stay", "stay_passes"} <= {r["name"] for r in db.q("SELECT name FROM sqlite_master WHERE type='table'")}
    stay.save_area(db, r["id"], dict(polygon=TRI, t_sec=0), "me")
    assert stay.save_stay(db, r["id"], dict(passes=[dict(start_sec=0.5, end_sec=2)]), "me")["stay_sec"] == 1.5
    assert judge.count_items(db, dict(stay="done")) == 1
    db.close()


def test_open_v14_database_fills_the_number_of_entries(tmp_path):
    """v14（侵入回数の列ができる前）で測った記録: 侵入回数は、通過の数（侵入なしは 0）として引き継ぐ"""
    p, ids = _project(tmp_path)
    db = p.db
    stay.save_stay(db, ids["A/deer_early.AVI"], dict(passes=[dict(start_sec=1, end_sec=2), dict(start_sec=3, end_sec=5)]), "me")
    stay.save_stay(db, ids["A/deer_late.AVI"], dict(entries=0), "me")
    path = db.path
    p.close()
    c = sqlite3.connect(path)                                          # v14 の形に戻す（entries の列がない）
    c.executescript("ALTER TABLE stay DROP COLUMN entries; UPDATE meta SET value='14' WHERE key='schema_version';")
    c.commit(); c.close()
    db = Database(path)
    assert stay.get_stay(db, ids["A/deer_early.AVI"])["entries"] == {"": 2}
    m = stay.get_stay(db, ids["A/deer_late.AVI"])
    assert m["entries"] == {"": 0} and m["no_entry"]
    assert db.q1("SELECT stay_state FROM items WHERE id=?", (ids["A/deer_late.AVI"],))["stay_state"] == 2
    db.close()


# ---------- 画面の台本 ----------
def _static(name):
    with open(os.path.join(ROOT, "static", name), encoding="utf-8") as f:
        return f.read()


def test_screen_texts_exist_in_both_languages():
    src = _static("i18n_stay.js")
    ja, en = src.split("Object.assign(I18N.en, {")
    key = re.compile(r"(?:^|[\s,{])([a-z_0-9]+): '")
    kj, ke = set(key.findall(ja)), set(key.findall(en))
    assert kj == ke and len(kj) > 100
    assert not re.search("[぀-ヿ㐀-鿿]", en)                       # 英語の側に日本語が入っていない
    used = set()
    for name in ("stay.js", "dialogs.js", "app.js", "boxedit.js", "index.html"):
        s = _static(name)
        used |= set(re.findall(r"\btf?\('((?:stay|ae|f_stay|ex_stay|mg_stay)[a-z_0-9]*)'", s))
        used |= set(re.findall(r'data-(?:t|title)="((?:stay|ae)_[a-z_0-9]*)"', s))
    assert used - kj <= {"f_stay_"}, sorted(used - kj)      # 名前の前半だけのもの（うしろに種類を付けて引く）は除く
    for k in ("stay_confirm_tip", "stay_next_in", "stay_next_out", "stay_next_more", "stay_next_entries", "stay_next_go", "stay_next_select", "stay_next_mode", "stay_next_cens", "stay_at_cens", "stay_cell_tip", "ae_hint_draw", "ae_hint_edit", "stay_area_own", "stay_area_from"):
        assert k in kj, k                                   # 名前を組み立てて引くもの


def test_page_loads_the_scripts_and_keeps_the_meaning_of_the_keys():
    html = _static("index.html")
    assert html.index("i18n_public.js") < html.index("i18n_stay.js") < html.index("/static/app.js")
    assert html.index("/static/judge.js") < html.index("/static/stay.js")
    for el in ('id="btnStay"', 'id="stayBox"', 'id="areaTools"', 'id="stayChip"', 'id="stayBand"', 'id="aeDone"', 'id="aeStatus"'):
        assert el in html, el
    assert 'id="aeSave"' not in html                                     # 有効範囲は、閉じた時点で保存する（保存のボタンはない）
    assert html.index('id="fixedRow"') < html.index('id="stayBox"') < html.index('id="spFields"')      # 欄は、種の下
    js = _static("stay.js")
    # キー（179 回目）: 「滞在時間」を出している間に動物を選んだ動画（stayHolds）でだけ、Enter = 次の段へ（侵入 → 退出 → 侵入回数 → 次の動画）、
    # Shift+Enter = 侵入なしで次の動画へ。それ以外では取らない（いつもの「確定して次へ」）。ほかのキーは取らない
    key = js.split("function stayKey(e) {")[1].split("\n}\n")[0]
    assert "if (!ST.panel || e.ctrlKey || e.metaKey || e.altKey) return false;" in key and "if (e.key !== 'Enter') return false;" in key
    # ↑ ↓ を取るのは、打ち切りの欄に色が付いている間（Enter で来た所）だけ
    assert "(e.key === 'ArrowUp' || e.key === 'ArrowDown') && !e.shiftKey && stayInMode() && ST.hit && ST.hit.f === 'cens'" in key
    assert "if (!stayHolds()) return false;" in key
    assert "if (e.repeat) return true;" in key                          # 押しっぱなしで、侵入と退出が続けて入らない
    assert "if (e.shiftKey) manualNoEntry(); else stayEnter();" in key
    # はじめの Enter は、滞在時間の入力に入るだけ（時刻は入れない。180 回目）。確定は、次へ進まない形で呼ぶ
    assert "if (!stayInMode()) { stayEnterMode(); return; }" in js
    assert "confirmAndNext({ noAdvance: true })" in js
    assert "ST_NO_HOLD = ['empty', 'area', 'human', 'vehicle', 'poor_visibility']" in js     # これだけの動画では、キーを取らない
    assert "ST.on" not in js and "manualEnter" not in js
    app = _static("app.js")
    assert app.index("stayKey(e)") < app.index("if (k === 'Enter') { e.preventDefault(); confirmAndNext(); return; }")
    assert "stayCanLeave()" in app and "stayOpen(d)" in app
    jd = _static("judge.js")
    assert "staySpeciesChanged()" in jd and "stayAfterConfirm" not in jd      # 確定しても止めない（Enter の段取りは stay.js の側）
    assert "async function advanceAfterConfirm() {" in jd
    assert "const advance = !(opts && opts.noAdvance === true) && S.settings.auto_advance !== false;" in jd
    # 次の対象を読み込んでいる途中（S.cur が番号だけ）の Enter では、確定しない（前の種が、まだ見ていない対象に付かないように）
    assert "if (!S.cur.kind) return;" in jd.split("async function confirmAndNext(opts) {")[1].split("S.busy = true;")[0]
    assert "'stay'" in _static("dialogs.js").split("const EX_CARDS = ")[1].split(";")[0]


def test_settings_remember_the_panel(tmp_path, monkeypatch):
    from trapnote import config
    monkeypatch.setattr(config, "SETTINGS_FILE", tmp_path / "settings.json")
    s = config.Settings()
    assert s.get("stay_panel") is False and s.get("stay_show_area") is True
    assert s.get("stay_area_color") == "#ff2fd6"                       # 輪郭のはじめの色（黄色は落ち葉と紛れた）
    s.update(dict(stay_panel=1, stay_show_area=0, stay_area_color="#00E5FF"))
    s2 = config.Settings()
    assert s2.get("stay_panel") is True and s2.get("stay_show_area") is False and s2.get("stay_area_color") == "#00e5ff"
    for bad in ("red", "#12345", "#12345g", "", None, 5):
        s2.update(dict(stay_area_color=bad))
        assert config.Settings().get("stay_area_color") == "#ff2fd6"    # 読めない色は、はじめの色に戻す
