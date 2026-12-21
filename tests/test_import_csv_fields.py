"""CSV の取り込みで、個体数と追加項目の列を読む（確認事項 184 回目）

- 項目の列の当たり: 列の名前が、項目のキー・日本語の名前・英語の名前と同じなら当てる。個体数は「頭数」などでも。パス・種・日時の列は使わない
- 欄の読み方（parse_field_cell）: 数、印、選択、複数選択、＋ で増やす項目。読めない値は入れずに報告する
- 種と項目: 種の行ごとの項目は、その行の種の判定に付く。対象ごとの項目は、値のあった行のもの。確認済みの対象は飛ばす（項目も入れない）
- 項目だけ: 判定、確認の状態、日時には触らない。確認済みの対象にも入る。同じ種の判定がない行は、入れずに報告する。履歴に残る
- 書き出した CSV を読み直すと、同じ値に戻る
"""
from __future__ import annotations

import csv
import json
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from trapnote import export, judge, scan  # noqa: E402
from trapnote.project import Project  # noqa: E402

FILES = ["S1/A/v1.AVI", "S1/A/v2.AVI", "S1/A/v3.AVI", "S1/B/v4.AVI", "S1/B/v5.AVI"]


def _project(tmp_path):
    root = tmp_path / "season"
    for rel in FILES:
        f = root / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(rel.encode() * 20)
    p = Project(str(root / "TrapNote"), root=str(root), create=True)
    p.update_settings(dict(pattern="^{season}/{station}"))
    p.species.add_defaults()
    scan.register(p, scan.walk_media(str(root), p.setting("skip_names")))
    base = [dict(x) for x in p.fields.fields]
    p.fields.update(base + [
        dict(key="weather", label_ja="天気", label_en="Weather", type="select", scope="item", options=["晴れ", "雨", "Snow"]),
        dict(key="snow_cm", label_ja="積雪", label_en="Snow depth", type="number", scope="item"),
        dict(key="marks", label_ja="特徴", label_en="Marks", type="multiselect", scope="species", options=["角", "首輪", "耳標"]),
    ])
    ids = {r["rel_path"].split("/", 1)[1]: r["id"] for r in p.db.q("SELECT id, rel_path FROM items")}
    return p, ids


def _csv(tmp_path, header, rows, name="in.csv"):
    path = tmp_path / name
    with open(path, "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh)
        w.writerow(header)
        w.writerows(rows)
    return str(path)


def _state(p, iid):
    return judge.item_state(p.db, iid)


def _sp(p, iid):
    """種のコード → その行の項目の値"""
    return {j["species"]: j["fields"] for j in _state(p, iid)["judgements"]}


FCOLS = dict(count="頭数", sex="性別", juvenile="幼獣", behaviour="行動", behaviour_start="開始", weather="Weather", snow_cm="積雪", marks="特徴")
HEADER = ["Season", "Station", "File", "Species", "頭数", "性別", "幼獣", "行動", "開始", "Weather", "積雪", "特徴"]


# ---------- 列の当たり ----------
def test_columns_are_guessed_from_keys_and_labels(tmp_path):
    p, _ = _project(tmp_path)
    path = _csv(tmp_path, ["Season", "Station", "File", "DateTime", "Species", "頭数", "SEX", "幼獣あり", "weather", "Snow depth", "memo", "Other"], [["S1", "A", "v1.AVI", "", "Deer", 2, "", "", "", "", "", ""]])
    pv = export.csv_preview(path, 6, p.fields.fields)
    assert pv["guess"]["fields"] == dict(count="頭数", sex="SEX", juvenile="幼獣あり", weather="weather", snow_cm="Snow depth", memo="memo")
    assert pv["guess"]["species"] == "Species" and pv["guess"]["path"] == ["Season", "Station", "File"]
    # 項目を渡さなければ、当たりは空（プロジェクトを開いていないときの形）
    assert export.csv_preview(path)["guess"]["fields"] == {}
    # 種や日時に当てた列は、項目には当てない。1 つの列は 1 つの項目にだけ
    f = [dict(key="species", label_ja="種", label_en="Species", type="text", scope="item"), dict(key="count", label_ja="個体数", label_en="Count", type="number", scope="species"),
         dict(key="n", label_ja="個体数", label_en="N", type="number", scope="item")]
    assert export.field_guess(["File", "Species", "個体数"], f, taken=["File", "Species"]) == dict(count="個体数")


# ---------- 欄の読み方 ----------
def test_cells_are_read_by_the_type_of_the_field(tmp_path):
    p, _ = _project(tmp_path)
    f = p.fields.by_key()
    cell = export.parse_field_cell
    assert cell(f["count"], " 3 ") == ({0: "3"}, []) and cell(f["count"], "２") == ({0: "2"}, []) and cell(f["count"], "2.5") == ({0: "2.5"}, [])
    assert cell(f["count"], "many") == ({}, ["many"]) and cell(f["count"], "nan") == ({}, ["nan"]) and cell(f["count"], "") == ({}, []) and cell(f["count"], None) == ({}, [])
    assert cell(f["count"], "1;2") == ({}, ["1;2"])                                         # 増やす項目でなければ、; で分けない
    assert cell(f["juvenile"], "TRUE") == ({0: "1"}, []) and cell(f["juvenile"], "○") == ({0: "1"}, []) and cell(f["juvenile"], "1") == ({0: "1"}, [])
    assert cell(f["juvenile"], "false") == ({}, []) and cell(f["juvenile"], "0") == ({}, []) and cell(f["juvenile"], "maybe") == ({}, ["maybe"])
    assert cell(f["sex"], "オス") == ({0: "オス"}, []) and cell(f["sex"], "male") == ({}, ["male"])
    assert cell(f["weather"], "snow") == ({0: "Snow"}, [])                                   # 大文字と小文字だけの違いは、選択肢の書き方にそろえる
    assert cell(f["marks"], "角, 首輪;角") == ({0: "角;首輪"}, []) and cell(f["marks"], "角、傷") == ({0: "角"}, ["傷"])
    assert cell(f["behaviour"], "移動;;採食") == ({0: "移動", 2: "採食"}, [])                # 増やす項目は、; の位置が seq
    assert cell(f["behaviour"], "移動;泳ぐ") == ({0: "移動"}, ["泳ぐ"])
    assert cell(f["behaviour_start"], "1.5;;12") == ({0: "1.5", 2: "12"}, [])
    assert cell(f["memo"], " a; b ") == ({0: "a; b"}, [])                                    # 文字は、そのまま


# ---------- 種と項目 ----------
def test_species_and_fields_are_imported_together(tmp_path):
    p, ids = _project(tmp_path)
    judge.save(p.db, ids["B/v5.AVI"], dict(species=["boar"], species_fields=dict(boar=dict(count=["4"])), fields=dict(weather=["雨"])), "me")      # 確認済み: 飛ばされる
    p.db.x("INSERT INTO field_values(item_id, judgement_id, field_key, seq, value) VALUES(?,?,?,?,?)", (ids["A/v2.AVI"], None, "weather", 0, "雨"))    # もとからある対象ごとの値
    path = _csv(tmp_path, HEADER, [
        ["S1", "A", "v1.AVI", "Deer", 3, "メス", "TRUE", "採食;移動", "2.5;10", "晴れ", 12, "角"],
        ["S1", "A", "v1.AVI", "Boar", 1, "", "", "", "", "", "", ""],
        ["S1", "A", "v2.AVI", "Deer", "", "", "", "", "", "", "", ""],                       # 項目は空: 対象ごとの値は、もとのまま
        ["S1", "A", "v3.AVI", "Empty", 5, "オス", "", "", "", "Snow", "", ""],               # 動物なし: 種ごとの項目は入れない。対象ごとの項目は入る
        ["S1", "B", "v4.AVI", "Deer", "たくさん", "male", "?", "", "", "storm", "x", "傷"],  # 読めない値
        ["S1", "B", "v5.AVI", "Deer", 9, "", "", "", "", "晴れ", "", ""],
    ])
    r = export.import_csv(p, path, ["Season", "Station", "File"], "Species", None, {}, "me", field_cols=FCOLS)
    assert (r["rows"], r["items"], r["skipped_verified"], r["unmatched_paths"], r["fields_only"]) == (6, 4, 1, 0, False)
    v1 = _sp(p, ids["A/v1.AVI"])
    assert v1["deer"] == dict(count=["3"], sex=["メス"], juvenile=["1"], behaviour=["採食", "移動"], behaviour_start=["2.5", "10"], marks=["角"])
    assert v1["boar"] == dict(count=["1"])
    assert _state(p, ids["A/v1.AVI"])["fields"] == dict(weather=["晴れ"], snow_cm=["12"]) and _state(p, ids["A/v1.AVI"])["status"] == "auto"
    assert _sp(p, ids["A/v2.AVI"]) == dict(deer={}) and _state(p, ids["A/v2.AVI"])["fields"] == dict(weather=["雨"])
    assert _sp(p, ids["A/v3.AVI"]) == dict(empty={}) and _state(p, ids["A/v3.AVI"])["fields"] == dict(weather=["Snow"])
    assert _sp(p, ids["B/v4.AVI"]) == dict(deer={}) and _state(p, ids["B/v4.AVI"])["fields"] == {}
    bad = {(b["field"], b["value"]): b["count"] for b in r["bad_values"]}
    assert bad == {("count", "たくさん"): 1, ("sex", "male"): 1, ("juvenile", "?"): 1, ("weather", "storm"): 1, ("snow_cm", "x"): 1, ("marks", "傷"): 1}
    # 確認済みの対象は、種も項目も、もとのまま
    assert _sp(p, ids["B/v5.AVI"]) == dict(boar=dict(count=["4"])) and _state(p, ids["B/v5.AVI"])["fields"] == dict(weather=["雨"])
    assert r["field_values"] == 12                                                           # v1: シカ 8 + イノシシ 1 + 対象 2、v3: 対象 1
    # 項目の列を選ばなければ、これまでと同じ（項目には触らない）
    r2 = export.import_csv(p, path, ["Season", "Station", "File"], "Species", None, {}, "me")
    assert (r2["items"], r2["field_values"], r2["bad_values"]) == (4, 0, [])
    assert _sp(p, ids["A/v1.AVI"]) == dict(deer={}, boar={}) and _state(p, ids["A/v1.AVI"])["fields"] == dict(weather=["晴れ"], snow_cm=["12"])


def test_as_verified_keeps_the_fields(tmp_path):
    p, ids = _project(tmp_path)
    path = _csv(tmp_path, HEADER, [["S1", "A", "v1.AVI", "Deer", 2, "オス", "", "", "", "", "", ""]])
    r = export.import_csv(p, path, ["Season", "Station", "File"], "Species", None, {}, "me", as_verified=True, field_cols=FCOLS)
    st = _state(p, ids["A/v1.AVI"])
    assert r["items"] == 1 and st["status"] == "verified" and st["verified_by"] == "me" and _sp(p, ids["A/v1.AVI"]) == dict(deer=dict(count=["2"], sex=["オス"]))


# ---------- 項目だけ ----------
def test_fields_only_leaves_the_judgements_alone(tmp_path):
    p, ids = _project(tmp_path)
    db = p.db
    judge.save(db, ids["A/v1.AVI"], dict(species=["deer", "boar"], species_fields=dict(deer=dict(count=["1"], sex=["オス"]), boar=dict(count=["1"])), note="見た"), "alice")
    judge.save(db, ids["A/v2.AVI"], dict(species=["deer"], species_fields=dict(deer=dict(count=["1"]))), "alice")
    judge.save(db, ids["A/v3.AVI"], dict(species=["boar"], species_fields=dict(boar=dict(count=["2"])), fields=dict(weather=["雨"])), "alice")
    before = {k: _state(p, i) for k, i in ids.items()}
    n_hist = db.scalar("SELECT COUNT(*) FROM history")
    path = _csv(tmp_path, HEADER, [
        ["S1", "A", "v1.AVI", "Deer", 3, "", "TRUE", "", "", "晴れ", 5, ""],                 # 個体数を 3 に。性別の欄は空: オスのまま
        ["S1", "A", "v1.AVI", "Boar", 2, "メス", "", "", "", "雨", 9, ""],                   # 対象ごとの項目は、はじめの行（晴れ、5）
        ["S1", "A", "v2.AVI", "Boar", 7, "", "", "", "", "Snow", "", ""],                    # この動画にイノシシの判定はない: 個体数は入れない。天気は入る
        ["S1", "A", "v3.AVI", "", "", "", "", "", "", "", 30, ""],                           # 種のない行: 対象ごとの項目だけ
        ["S1", "B", "v4.AVI", "Deer", 4, "", "", "", "", "", "", ""],                        # 未判定の動画: 判定は作らない
        ["S1", "B", "nothere.AVI", "Deer", 4, "", "", "", "", "", "", ""],
    ])
    r = export.import_csv(p, path, ["Season", "Station", "File"], "Species", None, {}, "bob", as_verified=True, field_cols=FCOLS, fields_only=True)
    assert (r["fields_only"], r["rows"], r["items"], r["skipped_verified"], r["unmatched_paths"]) == (True, 6, 3, 0, 1)
    assert r["species_mismatch"] == 2 and r["species_mismatch_examples"] == ["S1/A/v2.AVI: Boar", "S1/B/v4.AVI: Deer"]
    assert r["field_values"] == 8                                                            # v1: シカ 2 + イノシシ 2 + 対象 2、v2: 対象 1、v3: 対象 1
    a = _state(p, ids["A/v1.AVI"])
    assert _sp(p, ids["A/v1.AVI"]) == dict(deer=dict(count=["3"], sex=["オス"], juvenile=["1"]), boar=dict(count=["2"], sex=["メス"]))
    assert a["fields"] == dict(weather=["晴れ"], snow_cm=["5"])
    # 判定と確認の状態は、もとのまま
    for k in ("status", "verified_by", "verified_at", "note"):
        assert a[k] == before["A/v1.AVI"][k]
    assert [(j["species"], j["origin"], j["created_by"]) for j in a["judgements"]] == [("deer", "manual", "alice"), ("boar", "manual", "alice")]
    assert _sp(p, ids["A/v2.AVI"]) == dict(deer=dict(count=["1"])) and _state(p, ids["A/v2.AVI"])["fields"] == dict(weather=["Snow"])
    assert _sp(p, ids["A/v3.AVI"]) == dict(boar=dict(count=["2"])) and _state(p, ids["A/v3.AVI"])["fields"] == dict(weather=["雨"], snow_cm=["30"])
    assert _state(p, ids["B/v4.AVI"]) == before["B/v4.AVI"] and _state(p, ids["B/v5.AVI"]) == before["B/v5.AVI"]
    # 変えた対象は、履歴に残る（前と後）
    hist = db.q("SELECT item_id, action, by, before_json, after_json FROM history WHERE action='import' ORDER BY id")
    assert sorted(h["item_id"] for h in hist) == sorted([ids["A/v1.AVI"], ids["A/v2.AVI"], ids["A/v3.AVI"]]) and db.scalar("SELECT COUNT(*) FROM history") == n_hist + 3
    h1 = next(h for h in hist if h["item_id"] == ids["A/v1.AVI"])
    assert h1["by"] == "bob" and json.loads(h1["before_json"]) == before["A/v1.AVI"] and json.loads(h1["after_json"]) == a
    # もう一度読んでも、同じ（履歴は増えない）
    r2 = export.import_csv(p, path, ["Season", "Station", "File"], "Species", None, {}, "bob", field_cols=FCOLS, fields_only=True)
    assert r2["items"] == 3 and _state(p, ids["A/v1.AVI"]) == a and db.scalar("SELECT COUNT(*) FROM history") == n_hist + 3


def test_fields_only_needs_columns(tmp_path):
    p, ids = _project(tmp_path)
    path = _csv(tmp_path, HEADER, [["S1", "A", "v1.AVI", "Deer", 3, "", "", "", "", "晴れ", "", ""]])
    with pytest.raises(ValueError):
        export.import_csv(p, path, ["Season", "Station", "File"], "Species", None, {}, "me", fields_only=True)                                      # 項目の列がない
    with pytest.raises(ValueError):
        export.import_csv(p, path, ["Season", "Station", "File"], "", None, {}, "me", field_cols=dict(count="頭数"), fields_only=True)              # 種ごとの項目なのに、種の列がない
    # 対象ごとの項目だけなら、種の列がなくても入る。知らない項目のキーと、空の列は無視する
    r = export.import_csv(p, path, ["Season", "Station", "File"], "", None, {}, "me", field_cols=dict(weather="Weather", nokey="頭数", sex=""), fields_only=True)
    assert r["items"] == 1 and r["field_values"] == 1 and _state(p, ids["A/v1.AVI"])["fields"] == dict(weather=["晴れ"]) and _state(p, ids["A/v1.AVI"])["status"] == "new"


# ---------- 書き出した CSV を読み直す ----------
def test_exported_csv_reads_back(tmp_path):
    p, ids = _project(tmp_path)
    db = p.db
    judge.save(db, ids["A/v1.AVI"], dict(species=["deer", "boar"], species_fields=dict(deer=dict(count=["3"], sex=["メス"], juvenile=["1"], behaviour=["採食", "移動"], behaviour_start=["2.5", "10"],
                                                                                               behaviour_end=["4", ""], marks=["角;首輪"]), boar=dict(count=["2"])),
                                        fields=dict(weather=["Snow"], snow_cm=["40"], memo=["a; b"])), "alice")
    judge.save(db, ids["B/v4.AVI"], dict(species=["empty"], fields=dict(weather=["雨"])), "alice")
    want = {k: (_sp(p, i), _state(p, i)["fields"]) for k, i in ids.items()}
    out = str(tmp_path / "out.csv")
    export.export_csv(p, out, {})
    pv = export.csv_preview(out, 6, p.fields.fields)
    assert pv["guess"]["fields"] == {f["key"]: f["key"] for f in p.fields.fields}            # 書き出した CSV の列の名前は、項目のキー
    # 値を消してから、項目だけ読み直す
    db.x("DELETE FROM field_values")
    assert _sp(p, ids["A/v1.AVI"]) == dict(deer={}, boar={})
    r = export.import_csv(p, out, pv["guess"]["path"], pv["guess"]["species"], None, {}, "bob", field_cols=pv["guess"]["fields"], fields_only=True)
    assert r["bad_values"] == [] and r["species_mismatch"] == 0 and r["unmatched_paths"] == 0
    got = {k: (_sp(p, i), _state(p, i)["fields"]) for k, i in ids.items()}
    assert got == want
