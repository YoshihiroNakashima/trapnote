"""種の登録で、ほかの種と同じにできない欄（CSV 表記・キー）の扱い。

以前は、「1 種ずつ入れる」で CSV 表記を空にすると、和名だけの種はどれも「sp」になり、2 種めが「同じ CSV 表記の種がもうある」とみなされて登録できなかった。
  - 空の CSV 表記は、名前から作る（英名 → 学名 → 和名。species.auto_label）。ほかと重なれば 2、3… を付ける
  - 同じ種かどうかは、人が入れた値だけで比べる（名前から作った表記では比べない）
  - 入れた CSV 表記・キーがほかの種と重なっていれば、登録・保存をさせない（check_new / check_rows。画面は、入れている途中にこれを聞いて、欄を赤くする）
"""
from __future__ import annotations

import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from trapnote import server  # noqa: E402
from trapnote.species import FIXED, KEYS_RESERVED, SpeciesList, auto_label, load_csv  # noqa: E402


def _empty(tmp_path) -> SpeciesList:
    return SpeciesList(str(tmp_path / "TrapNote" / "species.csv"), initial="empty")


def _default(tmp_path) -> SpeciesList:
    return SpeciesList(str(tmp_path / "TrapNote" / "species.csv"))


def test_auto_label():
    assert auto_label(dict(name_en="Sika Deer", name_sci="Cervus nippon", name_ja="ニホンジカ")) == "SikaDeer"          # 英名があれば英名（前と同じ）
    assert auto_label(dict(name_sci="Apodemus speciosus", name_ja="アカネズミ")) == "ApodemusSpeciosus"
    assert auto_label(dict(name_ja="アカネズミ")) == "アカネズミ"                                                       # 和名だけ: 和名（前は、どれも sp）
    assert auto_label(dict(name_ja=" ニホン ジカ；亜種, a/b ")) == "ニホンジカ亜種ab"                                    # 空白と区切りの記号は入れない
    assert auto_label(dict(name_en="鼠")) == "鼠"
    assert auto_label({}) == ""


def test_japanese_only_species_can_be_registered_one_after_another(tmp_path):
    sl = _empty(tmp_path)
    rows = [sl.add(dict(name_ja=n, rank="種", enabled=1), strict=True) for n in ("アカネズミ", "ヒメネズミ", "ムササビ")]
    assert [r["name_ja"] for r in sl.rows] == ["アカネズミ", "ヒメネズミ", "ムササビ"]            # 3 種とも入る（前は、2 種めから 1 種めが返っていた）
    assert [r["csv_label"] for r in rows] == ["アカネズミ", "ヒメネズミ", "ムササビ"]
    assert len({r["code"] for r in rows}) == 3
    assert [r["csv_label"] for r in load_csv(sl.path)] == ["アカネズミ", "ヒメネズミ", "ムササビ"]    # ファイルにも書かれている
    assert sl.code_for_label("ヒメネズミ") == rows[1]["code"]                                     # CSV を読み戻すときに、種が 1 つに決まる


def test_same_name_returns_the_existing_species(tmp_path):
    sl = _empty(tmp_path)
    a = sl.add(dict(name_ja="アカネズミ", name_sci="Apodemus speciosus"), strict=True)
    sl.set_enabled([])
    assert sl.add(dict(name_ja="アカネズミ"), strict=True)["code"] == a["code"] and len(sl.rows) == 1
    assert sl.rows[0]["enabled"] == 1                                                            # 「使う」でなければ、「使う」にする
    assert sl.add(dict(name_en="Mouse", name_sci="apodemus SPECIOSUS"), strict=True)["code"] == a["code"]
    chk = sl.check_new(dict(name_ja="アカネズミ", csv_label="X", key="N"))
    assert chk["same"]["code"] == a["code"] and chk["problems"] == []                            # 同じ名前の種を使うときは、入れた CSV 表記・キーは見ない


def test_typed_label_and_key_must_be_unique(tmp_path):
    sl = _default(tmp_path)
    deer = next(r for r in sl.rows if r["code"] == "deer")
    n = len(sl.rows)
    for row, word in ((dict(name_ja="カヤネズミ", csv_label=deer["csv_label"].lower()), "CSV 表記"), (dict(name_ja="カヤネズミ", csv_label="empty"), "固定項目"),
                      (dict(name_ja="カヤネズミ", key=deer["key"].lower()), "キー"), (dict(name_ja="カヤネズミ", key="n"), "固定項目"), (dict(name_ja="カヤネズミ", key=","), "コマ送り")):
        with pytest.raises(ValueError) as e:
            sl.add(row, strict=True)
        assert word in str(e.value), (row, str(e.value))
    assert len(sl.rows) == n                                                                     # 断ったときは、何も変えない
    chk = sl.check_new(dict(name_ja="カヤネズミ", csv_label=deer["csv_label"], key=deer["key"]))
    assert chk["same"] is None and [p["field"] for p in chk["problems"]] == ["csv_label", "key"] and deer["name_ja"] in chk["problems"][0]["msg"]
    ok = sl.check_new(dict(name_ja="カヤネズミ"))
    assert ok == dict(label="カヤネズミ", auto=True, same=None, problems=[])
    assert sl.check_new({}) == dict(label="", auto=True, same=None, problems=[])                  # 名前がまだない
    # 名前から作る表記が、もうある表記・固定項目の表記と重なるときは、2、3… を付ける
    assert sl.check_new(dict(name_en="Deer"))["label"] == "Deer2" and sl.check_new(dict(name_en="Empty"))["label"] == "Empty2"
    r = sl.add(dict(name_en="Deer"), strict=True)
    assert r["csv_label"] == "Deer2" and r["code"] != "deer"


def test_timelapse_path_still_matches_by_typed_label(tmp_path):
    """Timelapse から読むとき（strict = False）は、入れた CSV 表記が同じ種を、同じ種として返す（前と同じ）"""
    sl = _default(tmp_path)
    n = len(sl.rows)
    assert sl.add(dict(name_en="Shika", csv_label="Deer", rank="", enabled=1))["code"] == "deer" and len(sl.rows) == n
    assert sl.add(dict(name_en="Okapi", csv_label="Okapi", rank="", enabled=1))["csv_label"] == "Okapi" and len(sl.rows) == n + 1


def test_table_check_and_save(tmp_path):
    sl = _default(tmp_path)
    assert sl.check_rows(sl.rows)["problems"] == []                                              # 既定の一覧に、重なりはない
    assert sl.check_rows(sl.rows)["labels"] == [r["csv_label"] for r in sl.rows]
    rows = [dict(r) for r in sl.rows]
    i_deer, i_boar = next(i for i, r in enumerate(rows) if r["code"] == "deer"), next(i for i, r in enumerate(rows) if r["code"] == "boar")
    rows[i_boar]["csv_label"] = "deer"                                                           # 大文字小文字が違うだけでも、同じ
    res = sl.check_rows(rows)
    assert sorted((p["i"], p["field"], p["level"]) for p in res["problems"]) == sorted([(i_deer, "csv_label", "error"), (i_boar, "csv_label", "error")])
    before = [dict(r) for r in sl.rows]
    with pytest.raises(ValueError) as e:
        sl.update(rows)
    assert "CSV 表記" in str(e.value) and sl.rows == before and load_csv(sl.path) == before        # 保存しない
    # キー: 同じキー、固定項目のキー、再生などに使うキー
    rows = [dict(r) for r in sl.rows]
    rows[i_boar]["key"] = rows[i_deer]["key"]
    assert {(p["i"], p["field"]) for p in sl.check_rows(rows)["problems"]} == {(i_deer, "key"), (i_boar, "key")}
    for k in [FIXED[0]["key"].lower(), KEYS_RESERVED[1]]:
        rows = [dict(r) for r in sl.rows]
        rows[i_boar]["key"] = k
        assert [(p["i"], p["field"], p["level"]) for p in sl.check_rows(rows)["problems"]] == [(i_boar, "key", "error")], k
        with pytest.raises(ValueError):
            sl.update(rows)
    # 同じ名前の行は、知らせるだけ（保存はできる）
    rows = [dict(r) for r in sl.rows]
    rows[i_boar]["name_ja"] = rows[i_deer]["name_ja"]
    res = sl.check_rows(rows)
    assert {(p["i"], p["field"], p["level"]) for p in res["problems"]} == {(i_deer, "name_ja", "warn"), (i_boar, "name_ja", "warn")}
    # CSV 表記を空にして保存すると、名前から作った表記が入る（ほかと重ならないように）
    rows = [dict(r) for r in sl.rows]
    rows[i_boar]["csv_label"] = ""
    rows[i_deer]["csv_label"] = "WildBoar"                                                       # イノシシの英名から作る表記を、先にシカが使っている
    res = sl.check_rows(rows)
    assert res["problems"] == [] and res["auto"][i_boar] and not res["auto"][i_deer] and res["labels"][i_boar] == "WildBoar2"
    sl.update(rows)
    by = {r["code"]: r["csv_label"] for r in sl.rows}
    assert by["deer"] == "WildBoar" and by["boar"] == "WildBoar2"
    # 名前のない行は、前と同じく捨てる
    rows = [dict(r) for r in sl.rows] + [dict(name_ja="", name_en="", name_sci="", csv_label="X")]
    sl.update(rows)
    assert len(sl.rows) == len(rows) - 1


def test_server_has_the_check_route():
    src = open(os.path.join(os.path.dirname(HERE), "trapnote", "server.py"), encoding="utf-8").read()
    assert 'r.add_post("/api/species/check", species_check)' in src
    assert "p.species.add(b, await io(S.taxa), strict=True)" in src                              # 画面の「1 種ずつ入れる」は、重なりを断る
    assert server.FILTER_KEYS                                                                     # 読み込める


def test_screen_texts_exist_in_both_languages():
    static = os.path.join(os.path.dirname(HERE), "static")
    pub = open(os.path.join(static, "i18n_public.js"), encoding="utf-8").read()
    js = open(os.path.join(static, "species.js"), encoding="utf-8").read()
    for key in ("as_sec_names", "as_req", "as_sec_out", "as_opt", "sp_uniq", "sp_uniq_tip", "as_csv_auto", "as_key_help", "as_same", "as_same_off", "as_ok_same", "sp_tbl_bad"):
        assert pub.count(f" {key}: '") == 2, key                                                 # 日本語と英語
        assert f"'{key}'" in js, key                                                             # 画面が使っている
    assert "/api/species/check" in js


def test_candidate_search_script():
    """候補の一覧（static/species.js の spCandidatesPane）: 探している間は、区分の印にかかわらず全部の候補から探す。見つからないときは「1 種ずつ入れる」へ案内する。
    動きそのものは、ブラウザで確かめる。ここは、決まりごとが残っているかだけを見る"""
    static = os.path.join(os.path.dirname(HERE), "static")
    js = open(os.path.join(static, "species.js"), encoding="utf-8").read()
    pub = open(os.path.join(static, "i18n_public.js"), encoding="utf-8").read()
    pane = js[js.index("function spCandidatesPane(box, o) {"):js.index("// ---------- 種リストの窓 ----------")]
    assert "if (text) return data.rows.filter(x => shown(x) && hit(x, text));" in pane                      # 探しているときは、f[groupOf(x)] も f.higher も見ない
    assert "o.onManual(prefillOf(f.q))" in pane and js.count("onManual:") == 2                              # 種リストの窓と、候補の窓の両方から「1 種ずつ入れる」へ
    assert "opts.prefill" in js
    for key in ("sk_searching", "sk_nohit", "sk_where_country", "sk_where_all", "sk_nohit_why", "sk_nohit_country", "sk_nohit_ja", "sk_nohit_manual", "sk_nohit_genus", "sk_nohit_btn", "sk_nohit_have"):
        assert pub.count(f" {key}: '") == 2, key
        assert f"'{key}'" in js, key
