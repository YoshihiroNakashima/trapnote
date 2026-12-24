/* 画面の大きさに合わせる（確認事項 186 回目）。app.js のあとに読み込む。

   小さい画面（ノート PC、表示倍率 125〜150%）で、上のバーが 2〜3 段、再生のバーが 3〜4 段に折り返して、動画と一覧に場所が残らなかった。
   ここでは 3 つのことをする。どれも、同じ部品（同じ id、同じ配線）を動かすだけで、作り直さない:
     1. 上のバーは、いつも 1 段。幅に入りきらないボタンは、「その他」の窓（#topMore）へ移す（要るものを最後まで残す順に。TOP_ORDER）
     2. 再生のバーは、背の低い窓（body.short）で 1 段に入りきらないときだけ、設定の類を歯車の窓（#vbPop）へ移す（VB_ORDER）
     3. 一覧の絞り込みと並べ方の欄は、帯（#filtBar）で畳める。背の低い窓では、はじめは畳んでおく（選んだ向きは localStorage に残す）
   背の低い窓 = 表示できる高さが SHORT_H 未満。左右の欄の幅は、style.css が窓の幅から決める */
const SHORT_H = 700;
const LAYOUT = { short: false, filt: null, timer: 0, sig: '' };      // filt: 'open' / 'fold'（人が選んだ向き）。null = 窓の高さで決める
// 幅が足りないときに「その他」へ移す順（はじめのものから移す。btnOpen、裏の処理、終了は、いつもバーに残す）
const TOP_ORDER = ['pathInput', 'verInfo', 'btnAgree', 'btnMerge', 'btnArchive', 'btnTimelapse', 'btnImport', 'btnCross', 'btnDetectOnly', 'btnTrain', 'btnRescan', 'btnLang', 'btnStay', 'btnExport', 'btnSpecies', 'btnDetect', 'btnSettings'];
// 再生のバーで、歯車の窓へ移す順（組は、いっしょに移す）
const VB_ORDER = [['vbEnhance'], ['vbOpenMode'], ['vbBoxMode', 'vbBoxesWrap'], ['vbLoopWrap'], ['vbEdit'], ['vbSteps'], ['vbSpeed']];

function layoutStore(patch) {
  try {
    const v = JSON.parse(localStorage.getItem('tn_layout') || '{}');
    if (patch) { Object.assign(v, patch); localStorage.setItem('tn_layout', JSON.stringify(v)); }
    return v;
  } catch (e) { return {}; }
}
function barShown(el) { return !!el && getComputedStyle(el).display !== 'none'; }
// 部品を窓へ移す（もとの場所に印を残す）。窓の中では、もとの並びの順にする
function barMove(el, pop) {
  if (!el || el.parentNode === pop) return;
  const mark = document.createComment('bar');
  el.parentNode.insertBefore(mark, el); el._barMark = mark;
  const before = [...pop.children].find(c => (c._barIdx || 0) > (el._barIdx || 0));
  pop.insertBefore(el, before || null);
}
function barRestore(pop) {
  [...pop.children].forEach(el => { const m = el._barMark; if (m && m.parentNode) { m.parentNode.insertBefore(el, m); m.remove(); } el._barMark = null; });
}
function popClose(pop, btn) { if (pop) pop.classList.add('hidden'); if (btn) btn.classList.remove('open'); }
function popOpen(pop, btn, up) {
  pop.classList.remove('hidden'); btn.classList.add('open');
  const r = btn.getBoundingClientRect(), host = pop.parentElement.getBoundingClientRect();      // 横はボタンの右端にそろえ、縦はバーの外に出す
  pop.style.left = 'auto'; pop.style.right = Math.max(4, Math.round(window.innerWidth - r.right)) + 'px';
  if (up) { pop.style.top = 'auto'; pop.style.bottom = Math.round(window.innerHeight - host.top + 2) + 'px'; pop.style.maxHeight = Math.max(80, Math.round(host.top - 10)) + 'px'; }
  else { pop.style.bottom = 'auto'; pop.style.top = Math.round(host.bottom + 2) + 'px'; pop.style.maxHeight = Math.max(80, Math.round(window.innerHeight - host.bottom - 10)) + 'px'; }
}
function popsClose() { popClose($('#topMore'), $('#btnMore')); popClose($('#vbPop'), $('#vbMore')); }
function popsOpen() { return !$('#topMore').classList.contains('hidden') || !$('#vbPop').classList.contains('hidden'); }

// ---------- 上のバー: いつも 1 段 ----------
function fitTopbar() {
  const bar = $('#topbar'), pop = $('#topMore'), more = $('#btnMore');
  if (!bar || !pop || !more) return;
  popClose(pop, more);
  barRestore(pop); more.classList.add('hidden');
  bar.classList.add('measuring');                    // 伸び縮みする部品（パスの欄、裏の処理）を、決まった幅にして測る（style.css）
  const over = () => bar.scrollWidth > bar.clientWidth + 1;
  if (over()) {
    more.classList.remove('hidden');
    for (const id of TOP_ORDER) {
      const el = document.getElementById(id);
      if (!barShown(el)) continue;
      barMove(el, pop);
      if (!over()) break;
    }
  }
  bar.classList.remove('measuring');
  if (!pop.children.length) more.classList.add('hidden');
}

// ---------- 再生のバー: 背の低い窓では 1 段 ----------
function fitVideoBar() {
  const bar = $('#videoBar'), pop = $('#vbPop'), more = $('#vbMore');
  if (!bar || !pop || !more) return;
  popClose(pop, more);
  barRestore(pop); more.classList.add('hidden'); bar.classList.remove('fold');
  if (!LAYOUT.short) return;                           // 背の高い窓では、これまでどおり折り返す（動画に十分な高さがある）
  // 測るときは、時刻とコマの欄を、長い動画でも足りる幅にしておく（開いた動画によって、段の数が変わらないように）
  const info = $('#vbInfo'), pos = $('#vbPos');
  info.style.minWidth = '112px'; pos.style.minWidth = '44px';
  const one = () => bar.offsetHeight <= $('#vbPlay').offsetHeight + 16;
  if (!one()) {
    more.classList.remove('hidden');
    for (const grp of VB_ORDER) {
      const els = grp.map(id => document.getElementById(id)).filter(barShown);
      if (!els.length) continue;
      els.forEach(el => barMove(el, pop));
      if (one()) break;
    }
  }
  info.style.minWidth = ''; pos.style.minWidth = '';
  if (pop.children.length) bar.classList.add('fold'); else more.classList.add('hidden');
}

// ---------- 一覧の絞り込みと並べ方の欄: 帯で畳む ----------
function filtFolded() { return LAYOUT.filt ? LAYOUT.filt === 'fold' : LAYOUT.short; }
function renderFiltBar() {
  const bar = $('#filtBar'), tools = document.querySelector('.list-tools');
  if (!bar || !tools) return;
  const folded = filtFolded();
  bar.classList.toggle('hidden', !S.project);
  tools.classList.toggle('folded', folded && !!S.project);
  $('#filtArrow').textContent = folded ? '▸' : '▾';
  const active = typeof activeFilterNames === 'function' ? activeFilterNames() : [];
  bar.classList.toggle('active', active.length > 0);
  // 畳んでいる間は、付けている条件を帯に出す（開いている間は、欄そのものが見えている）
  $('#filtSum').textContent = folded && active.length ? t('filt_sum').replace('{n}', active.length) + active.join(' · ') : '';
  bar.title = t('filt_bar_tip') + (active.length ? '\n' + active.join(' · ') : '');
}
function toggleFilt() {
  LAYOUT.filt = filtFolded() ? 'open' : 'fold';
  layoutStore({ filt: LAYOUT.filt });
  renderFiltBar();
  if (typeof renderWindow === 'function') renderWindow(true);      // 一覧の高さが変わった
}

// 絞り込みの「種」「拡張子」の印の窓: 背の低い窓でも、下にはみ出さない高さにする（中は送れる）
function fitMsel(pop) {
  if (!pop || pop.classList.contains('hidden')) return;
  pop.style.maxHeight = '';
  const room = window.innerHeight - pop.getBoundingClientRect().top - 8;
  if (room < pop.offsetHeight) pop.style.maxHeight = Math.max(120, Math.round(room)) + 'px';
}

// ---------- まとめ ----------
function layoutChanged(force) {       // 窓の大きさ、言語、版、プロジェクトが変わったときに呼ぶ。バーに関わるものが変わっていなければ、バーは触らない（開いている窓を閉じない）
  const short = window.innerHeight < SHORT_H;
  if (short !== LAYOUT.short) { LAYOUT.short = short; document.body.classList.toggle('short', short); }
  const sig = [window.innerWidth, window.innerHeight, typeof LANG === 'string' ? LANG : '', S.edition || '', $('#verInfo').textContent,
    ...['btnCross', 'btnTimelapse', 'btnImport', 'btnArchive'].map(id => ($('#' + id).classList.contains('hidden') ? 0 : 1))].join('|');
  if (force || sig !== LAYOUT.sig) { LAYOUT.sig = sig; fitTopbar(); fitVideoBar(); }
  renderFiltBar();
}
function layoutSoon() { clearTimeout(LAYOUT.timer); LAYOUT.timer = setTimeout(() => { layoutChanged(); if (typeof renderWindow === 'function') renderWindow(true); }, 60); }

function wireLayout() {
  LAYOUT.filt = layoutStore().filt || null;
  // もとの並びの順（窓の中の順に使う）
  [...document.querySelectorAll('#topbar .group > *')].forEach((el, i) => { el._barIdx = i + 1; });
  [...document.querySelectorAll('#videoBar > *')].forEach((el, i) => { el._barIdx = i + 1; });
  $('#btnMore').onclick = e => { e.stopPropagation(); const pop = $('#topMore'); if (pop.classList.contains('hidden')) { popsClose(); popOpen(pop, $('#btnMore'), false); } else popClose(pop, $('#btnMore')); $('#btnMore').blur(); };      // フォーカスを残さない（Enter や Space が、このボタンに取られないように）
  $('#vbMore').onclick = e => { e.stopPropagation(); const pop = $('#vbPop'); if (pop.classList.contains('hidden')) { popsClose(); popOpen(pop, $('#vbMore'), true); } else popClose(pop, $('#vbMore')); $('#vbMore').blur(); };
  // 「その他」の窓のボタンを押したら、窓を閉じる（押したボタンの働きは、そのまま）。再生の窓は、続けて選べるように開けておく
  $('#topMore').addEventListener('click', e => { if (e.target.closest('button')) popClose($('#topMore'), $('#btnMore')); });
  $('#vbPop').addEventListener('click', e => { if (e.target.closest('#vbEdit')) popClose($('#vbPop'), $('#vbMore')); });      // 「枠を編集」は、押したら道具がバーに出るので、窓は閉じる
  $('#pathInput').addEventListener('keydown', e => { if (e.key === 'Enter') popClose($('#topMore'), $('#btnMore')); });
  document.addEventListener('mousedown', e => { if (!e.target.closest('.barpop') && !e.target.closest('#btnMore') && !e.target.closest('#vbMore')) popsClose(); });
  // Esc は、窓が開いていれば、窓を閉じるだけ（ほかの Esc の働きには渡さない）
  document.addEventListener('keydown', e => { if (e.key === 'Escape' && popsOpen()) { popsClose(); e.preventDefault(); e.stopPropagation(); } }, true);
  $('#filtBar').onclick = () => { toggleFilt(); $('#filtBar').blur(); };
  window.addEventListener('resize', layoutSoon);
  layoutChanged();
}
wireLayout();
