"""画面の大きさに合わせる（確認事項 186 回目）

小さい画面（ノート PC、表示倍率 125〜150%）でも使えるように、上のバーを 1 段にし、入りきらない部品を窓へ移すようにした（static/layout.js）。
動きは、ブラウザの試験で見た（画面の大きさ 9 通り × 2 言語）。ここでは、その仕組みが頼っている決まりが、ページ、台本、スタイルにあることを見る:

- 移す部品と、移す先の窓、帯、歯車のボタンが、ページにある。台本の順の一覧にある id は、どれもページにある
- いつもバーに残すもの（プロジェクトを開く、裏の処理、終了）は、移す一覧に入っていない
- 窓は、それぞれのバーの中にある（再生のバーの部品は「#videoBar の下」という選び方で配線しているので、外へ出すと配線が切れる）
- 「確定して次へ」の段と、窓のいちばん下のボタンの段は、いつも見えるところに留まる
- 新しい文は、日本語と英語の両方にある
"""
from __future__ import annotations

import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)


def _read(name):
    with open(os.path.join(ROOT, "static", name), encoding="utf-8") as f:
        return f.read()


def _ids(js, name):
    m = re.search(r"const %s = \[(.*?)\];" % name, js, re.S)
    assert m, name
    return re.findall(r"'([A-Za-z0-9_]+)'", m.group(1))


def test_page_has_the_parts_and_loads_the_script_in_order():
    html = _read("index.html")
    for i in ("btnMore", "topMore", "filtBar", "filtArrow", "filtSum", "vbMore", "vbPop", "vbSteps", "vbLoopWrap"):
        assert html.count('id="%s"' % i) == 1, i
    assert html.index("/static/app.js") < html.index("/static/layout.js") < html.index("/static/player.js")
    # the popups are inside their bars
    top = html[html.index('<header id="topbar">'):html.index("</header>")]
    assert 'id="topMore"' in top and 'id="btnMore"' in top
    bar = html[html.index('<div id="videoBar">'):html.index("</section>")]
    assert 'id="vbPop"' in bar and 'id="vbMore"' in bar
    # the language is applied before the first fit of the bars
    tail = html[html.index("applyLang();"):]
    assert "layoutChanged(true)" in tail[:200]


def test_order_lists_name_controls_of_the_page():
    js, html = _read("layout.js"), _read("index.html")
    top = _ids(js, "TOP_ORDER")
    vb = _ids(js, "VB_ORDER")
    assert len(top) == len(set(top)) and len(vb) == len(set(vb))
    for i in top + vb:
        assert 'id="%s"' % i in html, i
    for pinned in ("btnOpen", "jobInfo", "btnQuit", "btnMore"):
        assert pinned not in top, pinned
    for pinned in ("vbPrev", "vbPlay", "vbNext", "vbSlider", "vbSliderWrap", "vbInfo", "vbMore", "boxTools", "areaTools"):
        assert pinned not in vb, pinned
    # every button of the two groups on the left of the top bar is either pinned or in the list (a new button must be given a place in the order)
    head = html[html.index('<header id="topbar">'):html.index('<div class="group right">')]
    for i in re.findall(r'<button id="([A-Za-z0-9_]+)"', head):
        assert i in top or i in ("btnOpen", "btnMore"), i


def test_rules_of_the_script():
    js = _read("layout.js")
    assert "const SHORT_H = 700;" in js
    assert "function filtFolded() { return LAYOUT.filt ? LAYOUT.filt === 'fold' : LAYOUT.short; }" in js      # the person's choice wins over the height of the window
    assert "if (!LAYOUT.short) return;" in js[js.index("function fitVideoBar"):js.index("function filtFolded")]   # a tall window keeps all controls on the video bar
    assert "if (force || sig !== LAYOUT.sig)" in js                                                              # bars are refitted only when something that matters changed
    assert "e.key === 'Escape' && popsOpen()" in js
    app = _read("app.js")
    assert "if (typeof layoutChanged === 'function') layoutChanged();" in app[app.index("function renderTarget"):app.index("function fillSelect")]
    assert "if (typeof renderFiltBar === 'function') renderFiltBar();" in app[app.index("function renderCounts"):app.index("function spFilterParse")]
    assert "root.style.removeProperty('--left-w')" in app and "root.style.removeProperty('--right-w')" in app       # a double click returns to the width for this window


def test_styles():
    css = _read("style.css")
    top = css[css.index("#topbar {"):css.index("}", css.index("#topbar {"))]
    assert "flex-wrap: nowrap" in top and "overflow: hidden" in top
    assert "--left-w: clamp(200px, 22vw, 300px); --right-w: clamp(290px, 30vw, 400px);" in css
    assert "grid-template-columns: var(--lw) minmax(0, 1fr) var(--rw);" in css
    assert ".btn-row.stick { position: sticky; bottom: 0;" in css
    assert "#modalBody > .modal-actions:last-child, #modalBody > div:only-child > .modal-actions:last-child { position: sticky;" in css
    assert ".list-tools.folded { display: none; }" in css
    assert "#videoBar.fold { flex-wrap: nowrap; }" in css
    assert ".barpop { position: fixed;" in css


def test_confirm_row():
    html = _read("index.html")
    a = html.index('<div class="btn-row stick">')
    b = html.index("</div>", a)
    row = html[a:b]
    assert 'id="btnConfirm"' in row and 'id="btnCopyPrev"' in row and 'id="btnClear"' not in row
    nxt = html[b:html.index("</div>", b + 6)]
    assert 'id="btnClear"' in nxt and 'id="btnUndo"' in nxt


def test_texts_in_both_languages():
    src = _read("i18n_public.js")
    ja = src[src.index("Object.assign(I18N.ja, {"):src.index("Object.assign(I18N.en, {")]
    en = src[src.index("Object.assign(I18N.en, {"):]
    for k in ("bar_more", "bar_more_tip", "filt_bar", "filt_bar_tip", "filt_sum", "vb_more_tip"):
        assert re.search(r"\b%s: '" % k, ja), k
        assert re.search(r"\b%s: '" % k, en), k
    html = _read("index.html")
    for k in ("bar_more", "bar_more_tip", "filt_bar", "filt_bar_tip", "vb_more_tip"):
        assert '"%s"' % k in html, k


def test_manuals_and_figures_describe_it():
    docs = os.path.join(ROOT, "docs")
    ja = open(os.path.join(docs, "manual.ja.md"), encoding="utf-8").read()
    en = open(os.path.join(docs, "manual.md"), encoding="utf-8").read()
    assert "その他 ▾" in ja and "絞り込みと並べ方" in ja and "小さい画面で使うとき" in ja
    assert "More ▾" in en and "Filters and sorting" in en and "On a small screen" in en
    for name, word in (("screen-layout.ja.svg", "その他 ▾"), ("screen-layout.svg", "More ▾")):
        svg = open(os.path.join(docs, "images", name), encoding="utf-8").read()
        assert word in svg and 'viewBox="0 0 1000 572"' in svg, name
