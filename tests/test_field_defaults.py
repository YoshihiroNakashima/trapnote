"""種の行ごとの項目の既定値（個体数 = 1）と書き出し。

書き出す値は、判定の欄に出ている値と同じにする（fields.species_values）:
  - 値が保存されていない項目は、既定値。自動判定をそのまま確定した対象（一括確定も）は、個体数が保存されていないので、以前は CSV の count が空になっていた
  - 「動物なし」「有効範囲」の行には、項目の値はない。以前は、Timelapse 形式の書き出しで、動物なしの行も個体数 1 になっていた
    （手で「動物なし」を選ぶと、個体数 1 を見えないまま保存してもいた）
"""
from __future__ import annotations

import csv
import os
import sqlite3
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from trapnote import camtrapdp, export, files_out, judge, scan, timelapse  # noqa: E402
from trapnote.db import now_iso  # noqa: E402
from trapnote.fields import NO_SPECIES_FIELDS, species_values  # noqa: E402
from trapnote.project import Project  # noqa: E402

NAMES = ["auto_kept", "auto_bulk", "typed", "empty_auto", "empty_legacy", "area", "two", "unjudged"]


def _project(tmp_path):
    root = tmp_path / "season"
    for n in NAMES:
        f = root / "ST01" / f"{n}.AVI"
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(n.encode() * 20)
    p = Project(str(root / "TrapNote"), root=str(root), create=True)
    p.species.add_defaults()
    scan.register(p, scan.walk_media(str(root), p.setting("skip_names")))
    ids = {os.path.splitext(os.path.basename(r["rel_path"]))[0]: r["id"] for r in p.db.q("SELECT id, rel_path FROM items")}
    assert set(ids) == set(NAMES)
    return p, ids


def _auto(p, iid, codes):
    """自動判定が付けた状態（未確認）にする"""
    for c in codes:
        p.db.x("INSERT INTO judgements(item_id, species, confidence, origin, model, created_at, created_by) VALUES(?,?,?,?,?,?,?)", (iid, c, 0.9, "auto", "m", now_iso(), "ai"))
    p.db.x("UPDATE items SET status='auto' WHERE id=?", (iid,))


def _fill(p, ids):
    for n, codes in (("auto_bulk", ["boar"]), ("empty_auto", ["empty"])):
        _auto(p, ids[n], codes)
    assert judge.bulk_verify(p.db, {}, "me") == 2                                                                  # 一括確定: 状態だけが変わる（値は保存されない）
    for n, codes in (("auto_kept", ["deer"]), ("two", ["deer", "boar"])):
        _auto(p, ids[n], codes)
    judge.save(p.db, ids["auto_kept"], dict(species=["deer"], species_fields={"deer": {}}), "me")                # 画面が何も送らなかったとき（前の版の画面）
    judge.save(p.db, ids["typed"], dict(species=["deer"], species_fields={"deer": {"count": ["3"], "sex": ["オス"]}}), "me")
    judge.save(p.db, ids["area"], dict(species=["area"], species_fields={"area": {"count": ["1"]}}), "me")
    judge.save(p.db, ids["two"], dict(species=["deer", "boar"], species_fields={"deer": {"count": ["2"]}, "boar": {}}), "me")
    # 前の版が保存した「動物なし」の個体数 1（いまの save は保存しない）
    _auto(p, ids["empty_legacy"], ["empty"])
    jid = p.db.q1("SELECT id FROM judgements WHERE item_id=?", (ids["empty_legacy"],))["id"]
    p.db.x("INSERT INTO field_values(item_id, judgement_id, field_key, seq, value) VALUES(?,?,?,?,?)", (ids["empty_legacy"], jid, "count", 0, "1"))


def test_species_values():
    defs = [dict(key="count", repeat=False, default="1"), dict(key="sex", repeat=False, default=""), dict(key="behaviour", repeat=True, default="x")]
    assert species_values(defs, {}, "deer") == {"count": {0: "1"}}
    assert species_values(defs, None, "human") == {"count": {0: "1"}}
    assert species_values(defs, {"count": {0: "3"}, "sex": {0: "メス"}, "behaviour": {0: "採食", 1: "移動"}}, "deer") == {"count": {0: "3"}, "sex": {0: "メス"}, "behaviour": {0: "採食", 1: "移動"}}
    for code in NO_SPECIES_FIELDS:
        assert species_values(defs, {"count": {0: "1"}}, code) == {}
    assert NO_SPECIES_FIELDS == ("empty", "area", "poor_visibility")


def test_save_keeps_no_fields_for_empty_and_area(tmp_path):
    p, ids = _project(tmp_path)
    try:
        judge.save(p.db, ids["typed"], dict(species=["empty"], species_fields={"empty": {"count": ["1"]}}), "me")
        judge.save(p.db, ids["area"], dict(species=["area"], species_fields={"area": {"count": ["1"]}}), "me")
        assert p.db.q("SELECT * FROM field_values") == []
        judge.save(p.db, ids["typed"], dict(species=["deer"], species_fields={"deer": {"count": ["1"]}}), "me")
        assert [(r["field_key"], r["value"]) for r in p.db.q("SELECT field_key, value FROM field_values")] == [("count", "1")]
    finally:
        p.close()


def test_csv_export_writes_the_default_count(tmp_path):
    p, ids = _project(tmp_path)
    try:
        _fill(p, ids)
        path = str(tmp_path / "out.csv")
        export.export_csv(p, path, {})
        with open(path, newline="", encoding="utf-8-sig") as fh:
            rows = list(csv.DictReader(fh))
        got = {}
        for r in rows:
            got.setdefault(os.path.splitext(r["File"])[0], []).append((r["Species"], r["count"], r["sex"]))
        assert got["auto_kept"] == [("Deer", "1", "")]            # 自動判定をそのまま確定: 個体数は既定値の 1（以前は空）
        assert got["auto_bulk"] == [("Boar", "1", "")]            # 一括確定も同じ
        assert got["typed"] == [("Deer", "3", "オス")]             # 入れた値は、そのまま
        assert got["two"] == [("Deer", "2", ""), ("Boar", "1", "")]
        assert got["empty_auto"] == [("Empty", "", "")]           # 動物なしに個体数はない
        assert got["empty_legacy"] == [("Empty", "", "")]         # 前の版が保存していた 1 も出さない
        assert got["area"] == [("Area", "", "")]
        assert got["unjudged"] == [("", "", "")]
    finally:
        p.close()


def test_timelapse_export_no_count_for_empty(tmp_path):
    p, ids = _project(tmp_path)
    try:
        _fill(p, ids)
        ddb = str(tmp_path / "season" / "out.ddb")
        r = timelapse.export_timelapse(p, ddb)
        assert r["rows"] == len(NAMES)
        con = sqlite3.connect(ddb)
        con.row_factory = sqlite3.Row
        try:
            tpl = {x["DataLabel"]: x["DefaultValue"] for x in con.execute("SELECT DataLabel, DefaultValue FROM TemplateTable")}
            got = {os.path.splitext(x["File"])[0]: dict(x) for x in con.execute("SELECT * FROM DataTable")}
        finally:
            con.close()
        assert tpl["count"] == "1"                                # テンプレートの既定値は 1 のまま（Timelapse で新しく付ける行のため）
        assert (got["auto_kept"]["Species"], got["auto_kept"]["count"]) == ("Deer", "1")
        assert (got["auto_bulk"]["Species"], got["auto_bulk"]["count"]) == ("Boar", "1")
        assert (got["typed"]["count"], got["typed"]["sex"]) == ("3", "オス")
        assert (got["two"]["Species"], got["two"]["Multispecies"], got["two"]["count"]) == ("Deer", "Boar", "2")
        for n in ("empty_auto", "empty_legacy"):                  # 動物なし: 個体数は 0（以前は、テンプレートの既定値の 1 になっていた）
            assert (got[n]["Species"], got[n]["count"], got[n]["sex"], got[n]["juvenile"]) == ("Empty", "0", "", "false"), n
        assert (got["area"]["Species"], got["area"]["count"]) == ("Area", "0")
        assert (got["unjudged"]["Species"], got["unjudged"]["count"]) == ("", "0")
    finally:
        p.close()


def test_file_export_list_has_the_default_count(tmp_path):
    p, ids = _project(tmp_path)
    try:
        _fill(p, ids)
        out = str(tmp_path / "out_files")
        r = files_out.export_files(p, list(ids.values()), out, keep_tree=True)
        assert r["n"] == len(NAMES)
        lists = [f for f in os.listdir(out) if f.lower().endswith(".csv")]
        assert len(lists) == 1
        with open(os.path.join(out, lists[0]), newline="", encoding="utf-8-sig") as fh:
            table = list(csv.reader(fh))
        head = table[0]
        ci, si = head.index("Count"), head.index("Species")
        by_file = {os.path.splitext(os.path.basename(row[0]))[0]: (row[si], row[ci]) for row in table[1:]}
        assert by_file["auto_kept"] == ("Deer", "1") and by_file["auto_bulk"] == ("Boar", "1") and by_file["typed"] == ("Deer", "3") and by_file["two"] == ("Deer;Boar", "2;1")
        for n, label in (("empty_auto", "Empty"), ("empty_legacy", "Empty"), ("area", "Area"), ("unjudged", "")):
            assert by_file[n] == (label, ""), n
    finally:
        p.close()


def test_camtrapdp_count_uses_the_default():
    """Camtrap DP の observations の count も、判定の欄に出ている値（値がなければ既定値の 1）"""
    defs = [dict(key="count", label_ja="個体数", label_en="Count", type="number", scope="species", repeat=False, default="1"),
            dict(key="sex", label_ja="性別", label_en="Sex", type="select", scope="species", repeat=False, default="")]
    recs, _, tags, _ = camtrapdp._species_fields(species_values(defs, {}, "deer"), defs)
    assert recs == [{"count": "1"}] and tags == []
    recs, _, _, _ = camtrapdp._species_fields(species_values(defs, {"count": {0: "3"}}, "deer"), defs)
    assert recs == [{"count": "3"}]
    recs, _, _, _ = camtrapdp._species_fields(species_values(defs, {"count": {0: "1"}}, "empty"), defs)
    assert recs == [{}]
