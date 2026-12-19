"""一覧の「表示する拡張子」（絞り込みの ext）と、一覧の選択が使う id の並び。

ext = 一覧に出す拡張子（"avi,mp4"）。空なら全部。名前の終わりで見る（大文字小文字は区別しない）。件数・id の並び（全選択・範囲選択）・書き出しも、同じ条件で動く。
フォルダの選択と同じ扱い: 画面の「絞り込み中 ✕」（clearFilters）では外さない。
"""
from __future__ import annotations

import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from trapnote import export, judge, scan, server  # noqa: E402
from trapnote.project import Project  # noqa: E402

FILES = ["ST01/IMG_0001.AVI", "ST01/IMG_0002.avi", "ST01/IMG_0003.MP4", "ST01/IMG_0003.JPG", "ST02/a.b.MP4", "ST02/IMG_0009.jpeg", "ST02/clip.mov", "ST02/navi.MP4"]


def _project(tmp_path):
    root = tmp_path / "season"
    for rel in FILES:
        f = root / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(rel.encode() * 10)
    p = Project(str(root / "TrapNote"), root=str(root), create=True)
    scan.register(p, scan.walk_media(str(root), p.setting("skip_names")))
    return p


def _names(p, f):
    where, params = judge.build_where(f)
    return sorted(r["name"] for r in p.db.q(f"SELECT name FROM items WHERE {where}", params))


def test_ext_list():
    assert judge.ext_list("avi,mp4") == ["avi", "mp4"]
    assert judge.ext_list(" .AVI , Mp4,,avi ") == ["avi", "mp4"]                  # 点・大文字・空白・重なりをそろえる
    assert judge.ext_list(["JPG", ".jpeg"]) == ["jpg", "jpeg"]
    assert judge.ext_list("a%vi,m_p4,';--") == ["avi", "mp4"]                     # 英数字だけにする（LIKE の記号を残さない）
    assert judge.ext_list("") == [] and judge.ext_list(None) == []


def test_ext_filter(tmp_path):
    p = _project(tmp_path)
    try:
        assert len(_names(p, {})) == len(FILES)
        assert _names(p, dict(ext="avi")) == ["IMG_0001.AVI", "IMG_0002.avi"]                     # 大文字小文字は区別しない。navi.MP4 は入らない
        assert _names(p, dict(ext="mp4")) == ["IMG_0003.MP4", "a.b.MP4", "navi.MP4"]              # 最後の点のあと
        assert _names(p, dict(ext="jpg,jpeg")) == ["IMG_0003.JPG", "IMG_0009.jpeg"]
        assert _names(p, dict(ext="avi,mp4", folder_prefix="ST02")) == ["a.b.MP4", "navi.MP4"]    # ほかの条件と「かつ」
        assert _names(p, dict(ext="wmv")) == []
        ids = judge.list_ids(p.db, dict(ext="avi,mov"), "name", False)                            # 全選択・範囲選択が使う並びも、同じ条件
        assert [r["name"] for r in (p.db.q1("SELECT name FROM items WHERE id=?", (i,)) for i in ids)] == ["IMG_0001.AVI", "IMG_0002.avi", "clip.mov"]
        path = str(tmp_path / "x.csv")
        assert export.export_csv(p, path, dict(ext="mov"))["items"] == 1                          # 書き出しも同じ
    finally:
        p.close()


def test_ext_counts(tmp_path):
    p = _project(tmp_path)
    try:
        got = judge.ext_counts(p.db)
        assert got == [dict(ext="mp4", kind="video", n=3), dict(ext="avi", kind="video", n=2), dict(ext="mov", kind="video", n=1),
                       dict(ext="jpeg", kind="image", n=1), dict(ext="jpg", kind="image", n=1)]      # 動画が先、数の多い順
        p.db.x("UPDATE items SET missing=1 WHERE name='clip.mov'")
        assert "mov" not in [x["ext"] for x in judge.ext_counts(p.db)]                           # 見つからないファイルは数えない
    finally:
        p.close()


def test_wiring():
    assert "ext" in server.FILTER_KEYS                                                           # 画面から届く
    src = open(os.path.join(ROOT, "trapnote", "server.py"), encoding="utf-8").read()
    assert 'r.add_get("/api/items/exts", items_exts)' in src
    assert src.index('r.add_get("/api/items/exts"') < src.index('r.add_get("/api/items/{id}"')    # /api/items/{id} より先（そうでないと exts が id として読まれる）
    app = open(os.path.join(ROOT, "static", "app.js"), encoding="utf-8").read()
    html = open(os.path.join(ROOT, "static", "index.html"), encoding="utf-8").read()
    assert 'id="fExt"' in html and 'id="fExtPop"' in html
    assert re.search(r"filter: \{[^}]*\bext: ''", app)                                           # 絞り込みの鍵にある（別窓とのやりとり・保存に乗る）
    clear = app[app.index("function clearFilters()"):]
    clear = clear[:clear.index("\n}")]
    assert not re.search(r"\bext\b", clear)                                                      # 「絞り込み中 ✕」では外さない
    pub = open(os.path.join(ROOT, "static", "i18n_public.js"), encoding="utf-8").read()
    for key in ("ext_all", "ext_tip", "ext_title", "ext_pick_all", "ext_pick_video", "ext_pick_image", "ext_need_one", "ext_help", "ext_empty", "ext_show_all", "sel_help"):
        assert pub.count(f" {key}: '") == 2, key
        assert f"'{key}'" in app or f'"{key}"' in html, key
    srch = open(os.path.join(ROOT, "static", "i18n_search.js"), encoding="utf-8").read()
    assert srch.count("  adv_ext: '") == 2


def test_list_selection_script():
    """一覧の選択（static/app.js）の決まりごと。動きそのものは、ブラウザで確かめる（docs の確認の記録）。ここは、消してはいけない所が残っているかだけを見る"""
    app = open(os.path.join(ROOT, "static", "app.js"), encoding="utf-8").read()
    css = open(os.path.join(ROOT, "static", "style.css"), encoding="utf-8").read()
    key = app[app.index("function onKey(e) {"):]
    assert key.index("key0.toLowerCase() === 'a' && !isTextEntry(e.target)") < key.index("if (modalOpen())") < key.index("if (inInput(e))")      # Ctrl+A は、窓が開いていても、選ぶ欄にフォーカスがあっても、先に受ける
    assert "ul.addEventListener('mousedown'" in app and "function paintSelection()" in app and "function extendSelection(step)" in app
    assert re.search(r"#itemList[^{]*\{[^}]*user-select: none", css)                             # 一覧では、ブラウザの文字の選択をさせない
    rng = app[app.index("function selectRange(i, add) {"):app.index("function extendSelection(step) {")]
    assert "const base = add ? new Set(S.selBase || []) : new Set();" in rng                     # Shift+クリックは、範囲を置き換える（Ctrl も押していれば足す）
    assert "listIds()" in rng and "currentIds()" not in rng                                      # id の並びは、覚えているものを使う
