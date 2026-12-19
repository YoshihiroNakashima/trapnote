"""追加項目を足す（「＋ 項目」の窓と、設定 → 追加項目。確認事項 176 回目）

「足しました」と出るのに項目が出ない、を防ぐ:
  - もうあるキーと同じ名前の項目を足しても、落とさずに、_2, _3 … を付けて残す
  - キーの決め方（英数字と _、前後の _ は落とす）は、サーバーと画面で同じ
  - キーに使えない名前（CSV の決まった列）の一覧が、書き出しの列と食い違っていない
"""
from __future__ import annotations

import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from trapnote import export, stay  # noqa: E402
from trapnote.fields import DEFAULT_FIELDS, RESERVED_KEYS, Fields, norm_key, unique_key  # noqa: E402


def _fields(tmp_path):
    return Fields(str(tmp_path / "fields.json"))


def test_key_normalisation():
    assert norm_key("  Wind speed (m/s) ") == "Wind_speed_m_s"
    assert norm_key("count_") == "count" and norm_key("__x__") == "x" and norm_key("天気") == "" and norm_key(None) == ""
    assert unique_key("count", {"count"}) == "count_2" and unique_key("count", {"count", "count_2"}) == "count_3" and unique_key("wind", {"count"}) == "wind"


def test_added_field_with_a_colliding_key_is_kept(tmp_path):
    """以前の画面は、重なりを避けて count_ と送っていた。サーバーが終わりの _ を落として count に戻し、重なりとして、足した項目を落としていた"""
    f = _fields(tmp_path)
    base = [dict(x) for x in f.fields]
    assert [x["key"] for x in base] == [x["key"] for x in DEFAULT_FIELDS]
    f.update(base + [dict(key="count_", label_ja="Count", label_en="Count", type="text", scope="item", order=len(base))])
    keys = [x["key"] for x in f.fields]
    assert keys == [x["key"] for x in DEFAULT_FIELDS] + ["count_2"]
    new = f.by_key()["count_2"]
    assert (new["label_en"], new["scope"], new["type"]) == ("Count", "item", "text")
    assert Fields(f.path).by_key()["count_2"]["label_en"] == "Count"            # 保存されている（読み直しても残る）
    # 同じキーを 3 つ送っても、3 つとも残る
    f.update(base + [dict(key="sex", label_ja="a", type="text", scope="item"), dict(key="sex", label_ja="b", type="text", scope="item")])
    assert [x["key"] for x in f.fields][-2:] == ["sex_2", "sex_3"] and [x["label_ja"] for x in f.fields][-2:] == ["a", "b"]


def test_fields_without_a_usable_key_get_one(tmp_path):
    f = _fields(tmp_path)
    base = [dict(x) for x in f.fields]
    f.update(base + [dict(key="", label_ja="天気", type="text", scope="item"), dict(key="", label_ja="積雪", type="select", scope="item", options="なし、少し, 多い")])
    a, b = f.fields[-2:]
    assert a["key"] != b["key"] and a["key"].startswith("field") and b["key"].startswith("field")
    assert (a["label_ja"], b["label_ja"]) == ("天気", "積雪") and b["options"] == ["なし", "少し", "多い"]


def test_case_is_kept_for_existing_keys(tmp_path):
    """大文字と小文字が違うキーは、別のものとして残す（Timelapse から取り込んだ項目は、テンプレートの名前がそのままキーで、値もその名前で入っている）"""
    f = _fields(tmp_path)
    base = [dict(x) for x in f.fields]
    f.update(base + [dict(key="Count", label_ja="Count", type="number", scope="item")])
    assert [x["key"] for x in f.fields][-1] == "Count"


def test_reserved_keys_cover_the_export_columns(tmp_path):
    for col in export.BASE_COLS + export.ITEM_COLS + export.SP_COLS:
        assert col in RESERVED_KEYS, col
    assert "Seq" in RESERVED_KEYS                                              # ＋で増やした記録の CSV（export_records_csv）の列
    for col in stay.CSV_COLS:                                                   # 滞在時間の列（CSV の終わりに入る）
        assert col in RESERVED_KEYS, col
    assert {"Season", "Station", "File", "DateTime", "Species"} <= set(stay.PASS_COLS) & set(RESERVED_KEYS)
    d = _fields(tmp_path).to_dict()
    assert d["reserved"] == list(RESERVED_KEYS) and [x["key"] for x in d["fields"]] == [x["key"] for x in DEFAULT_FIELDS]
    assert not ({k.lower() for k in RESERVED_KEYS} & {x["key"].lower() for x in DEFAULT_FIELDS})      # はじめからある項目が、使えない名前に当たっていない


# ---------- 画面の台本 ----------
def _static(name):
    with open(os.path.join(ROOT, "static", name), encoding="utf-8") as fh:
        return fh.read()


def test_dialog_marks_what_is_required():
    js = _static("dialogs.js")
    body = js[js.index("async function addFieldDialog(scope)"):js.index("// ---------- 書き出し ----------")]
    assert "q('#afType').value = 'text';" in body                               # はじめの型は、名前だけで足せる「自由記述」
    assert "if (listed && !opts.length) need.push('opts');" in body             # 選択肢の型は、選択肢がないと足せない
    assert "q('#mOk').disabled = items.length > 0;" in body and 'id="mOk" class="primary" disabled' in body
    assert "fd_req_one" in body and "fd_req'" in body and "classList.toggle('need'" in body      # 必須の印と、空の必須の欄の色
    assert "res.fields || []).some(f => f.key === nf.key)" in body               # 保存された並びに入っていることを確かめてから「足しました」
    assert "key += '_'" not in js                                                # 以前の重なりの避け方（サーバーが落とす _ を足す）は使わない
    # キーの決め方が、サーバー（fields.norm_key）と同じ
    assert "replace(/[^A-Za-z0-9_]+/g, '_').replace(/^_+|_+$/g, '')" in js
    assert re.search(r"function tf\(key, vars\)", _static("i18n.js")) and "function tf(" not in _static("stay.js")      # 文の差し替えは i18n.js に 1 つ


def test_new_texts_exist_in_both_languages():
    pub = _static("i18n_public.js")
    js = _static("dialogs.js")
    used = set(re.findall(r"\btf?\('(fd_[a-z_0-9]+)'", js)) | {"fd_th_text", "fd_th_number", "fd_th_select", "fd_th_multiselect", "fd_th_check", "fd_th_time",
                                                             "fd_scope_help_item", "fd_scope_help_species", "fd_need_i_name", "fd_need_i_opts", "fd_need_i_fix",
                                                             "fd_added_species_hint", "fd_added_item_hint", "fd_key_help_auto", "fd_key_help"}
    used -= {"fd_th_", "fd_scope_help_", "fd_need_i_"}
    both = _static("i18n.js") + pub
    for k in sorted(used):
        assert len(re.findall(rf"(?<![a-z_0-9]){k}: '", both)) == 2, k             # 日本語と英語の両方にある
    en = pub[pub.index("fd_sec_name: 'Name'"):pub.index("fd_tbl_opts: 'No options entered")]
    assert not re.search("[぀-ヿ㐀-鿿]", en)
