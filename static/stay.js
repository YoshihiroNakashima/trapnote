'use strict';
/* 有効範囲（手で描く多角形）と、滞在時間の手動計測。areacheck（RESTimer）の「有効範囲」の手描きと「手動計測」を移したもの（確認事項 175 回目）。
   177 回目に、使い方に合わせて作り直した。サーバー側は trapnote/stay.py。
   ツールバーの「滞在時間」で、右の欄の種の下に「有効範囲と滞在時間」（#stayBox）を出す（設定 stay_panel）。出していない間は、何も変わらない。

   「滞在時間」を出している間に、動物を選んだ動画でのキー（179 回目の流れに、180 回目に「入力に入る」段を戻した）:
     Enter        順に進む: 種を確定して、滞在時間の入力に入る（時刻は入れない。ST.mode）→ 侵入の時刻を記録（止まっていれば、再生も始める）→ 退出の時刻を記録
                  → 打ち切りの欄へ（↑ ↓ で 0 / 1 を変える）→ 侵入回数の欄へ → 次の動画へ。時刻は、いまの再生位置。Enter で来た欄に色を付ける。
                  「+ 行」で足した空の行があれば、侵入回数の欄へ行く前に、その行の侵入・退出・打ち切りへ進む。
                  侵入・退出の欄をクリックして Enter を押すと、いまの再生位置をその欄に入れ直す（数値を打ってから Enter なら、その値にする）
     Shift+Enter  侵入なしで次の動画へ: 入力した時刻を消し、侵入回数を 0 にして、種を確定して次の動画へ（入力に入る前でも、入ったあとでも）
   動物なし・人・車・有効範囲だけの動画と、種を選んでいない動画では、どちらのキーも、いつものとおり（確定して次へ）。出していない間は、何も変わらない。

   有効範囲: 動画を止めたコマ（か静止画）の上に多角形を描く。頂点は、画像の左上を (0, 0)、右下を (1, 1) とした比で持つ（mediaRect で画面の位置に直す）。
     描く: クリックで頂点、最初の点をクリックかダブルクリックで閉じる、右クリックで 1 点戻す。閉じた時点で保存して、描くのを終える（保存のボタンはない）
     直す（「範囲を直す」）: 頂点をドラッグ、辺の ○ や辺の上をクリックで頂点を足す、頂点を右クリック（か選んで Delete）で消す、Ctrl+Z / Ctrl+Y、D で描き直す。変えるたびに保存する。
       終わるのは、Esc・Enter・「終わる」・再生・ほかの動画へ移ったとき。D や Delete を取るのは、この間だけ
   1 つの地点（同じフォルダ）に 1 つ。消すまで、その地点の動画に輪郭（色は設定 stay_area_color。はじめは赤紫）で出し続ける。地点が変われば、その地点のものに替わる（なければ出ない）

   滞在時間: 通過（範囲に入ってから出るまで）ごとに、侵入と退出の秒。打ち切り（動画の終わりまで範囲の中にいた）は、0 / 1 を選ぶ（はじめは 0）。
   侵入回数（有効範囲に入った回数）は、表の下の欄。はじめは空で、Enter で侵入を記録した時点で通過の数が入り、手で直せる（直したあとは、自動では変えない）。
   記録は 0.7 秒後に自動で保存し、ほかの動画へ移るときにも保存する */

const ST = { panel: false, proj: null, id: null, kind: null, area: null, loaded: [], rows: [], entries: {}, entTouched: {},
  dirty: false, saving: false, savedAt: '', timer: null, flash: '', flashTimer: null, hit: null, going: false, mode: null };      // hit: いま Enter で入れた欄（色を付ける）。{ i, f } か { ent: 種 }。mode: 滞在時間の入力に入っている対象の番号
/* AE.target: いま直している記録を持つ対象（まだなければ null）。AE.fresh: 新しく描いている・描き直している（閉じたら、いま見ている対象・コマのものとして保存する）。
   AE.chain: 保存を 1 つずつ順に送るための列（前の保存の返事の前に次を送ると、置き換えの順が狂う）。AE.pending: まだ返事のない保存の数 */
const AE = { on: false, poly: null, drawing: false, pts: [], sel: -1, hover: -1, drag: null, undo: [], redo: [], mouse: null, fresh: false, target: null,
  saveTimer: null, chain: Promise.resolve(), pending: 0, savedAt: 0, linger: null };
const AE_COLOR = '#ff2fd6';      // 有効範囲の輪郭の、はじめの色（赤紫。黄色は落ち葉と紛れた。設定 stay_area_color で変えられる）
function areaColor() { const c = S.settings && S.settings.stay_area_color; return /^#[0-9a-f]{6}$/i.test(c || '') ? c : AE_COLOR; }
const AE_HIT_V = 9, AE_HIT_E = 10, AE_MID_MIN = 18;      // つかめる距離（px）: 頂点、辺。辺がこれより短ければ、中点の ○ を出さない
const ST_NOT_SPECIES = ['empty', 'area'];                // 通過の種にならない固定項目（動物なし、有効範囲の動画）
const ST_NO_HOLD = ['empty', 'area', 'human', 'vehicle', 'poor_visibility']; // これだけを選んだ動画では、Enter は滞在時間の記録にならない（測るものがない。いつものとおり確定して次へ）

function stayHasVideo() { const v = player(); return !!(S.cur && S.cur.kind === 'video' && ST.id === S.cur.id && !v.classList.contains('hidden') && v.src); }
function stayPanelOn() { return ST.panel; }
/* 通過の種の候補: いま右の欄で選んでいる種（確定の前でも）。動物なしと有効範囲は除く。まだ読み込み中なら、保存してある判定の種 */
function staySpecies() {
  const cur = (S.cur && ST.id === S.cur.id) ? (S.sel || []) : ST.loaded;
  return cur.filter(c => !ST_NOT_SPECIES.includes(c));
}

// ---------- 欄を出す・隠す ----------
/* ほかのプロジェクトを開く前（openProjectPath が訊く）: 入力の途中のものを、いまのプロジェクトに保存する */
async function stayBeforeProject() {
  if (AE.on) await areaEditEnd();
  try { await manualFlush(); } catch (e) { /* 保存できなくても、開くのは止めない */ }
  return true;
}
/* プロジェクトが変わったら、前のプロジェクトの対象の番号と入力を持ち越さない（番号は、プロジェクトごとに振ってある。遅れて保存が走ると、別のプロジェクトの同じ番号に書いてしまう） */
function stayResetIfProjectChanged() {
  const dir = (S.project && S.project.dir) || '';
  if (dir === ST.proj) return;
  ST.proj = dir;
  clearTimeout(ST.timer); ST.timer = null; clearTimeout(AE.saveTimer); AE.saveTimer = null;
  ST.id = null; ST.kind = null; ST.area = null; ST.loaded = []; ST.rows = []; ST.entries = {}; ST.entTouched = {}; ST.dirty = false; ST.savedAt = ''; ST.flash = ''; ST.hit = null; ST.mode = null;
  if (AE.on) areaEditClose();
}
function staySync() {      // 設定を読み直したとき（setSnapshot）
  stayResetIfProjectChanged();
  const on = !!(S.settings && S.settings.stay_panel);
  if (on !== ST.panel) { ST.panel = on; stayApplyPanel(); if (on && S.cur && S.cur.kind) stayOpen(S.cur); }      // ほかの窓で切り替えたときも、いまの対象の分を読む
  else stayApplyPanel();
}
function stayApplyPanel() {
  const b = $('#btnStay'); if (b) b.classList.toggle('active', ST.panel);
  const box = $('#stayBox'); if (box) box.classList.toggle('hidden', !ST.panel);
  stayConfirmLabel();
}
async function setStayPanel(on) {
  if (!on && AE.on) await areaEditEnd();
  if (!on) manualFlush();
  ST.panel = on; S.settings.stay_panel = on;
  api('/api/settings', { stay_panel: on }).catch(() => {});
  stayApplyPanel();
  if (on && S.cur && S.cur.kind) await stayOpen(S.cur);
  renderStay(); drawBoxes();
  if (typeof renderFilters === 'function') renderFilters();
  if (on) { const box = $('#stayBox'); try { box.scrollIntoView({ block: 'nearest' }); } catch (e) { /* 動かせなくてもよい */ } }
}
/* Enter の扱い（上の説明のとおり）。
   stayHolds: 「滞在時間」を出していて、動画で、動物を選んでいて、一覧の複数選択がない。このときだけ、Enter と Shift+Enter が滞在時間のキーになる
   stayStep : 次の Enter で起きること。'out'（侵入だけ記録した通過の退出）/ 'in'（空の行の侵入）/ 'entries'（時刻を入れる所がもうない: 侵入回数の欄へ） */
function stayHolds() { return !!(ST.panel && S.cur && S.cur.kind === 'video' && ST.id === S.cur.id && !S.picked.size && (S.sel || []).some(c => !ST_NO_HOLD.includes(c))); }
function stayStep() {
  const open = ST.rows.findIndex(r => r.start != null && r.end == null);
  if (open >= 0) return { step: 'out', i: open };
  const blank = ST.rows.findIndex(r => r.start == null && r.end == null);
  if (blank >= 0) return { step: 'in', i: blank };
  return { step: 'entries' };
}
/* 「確定して次へ」のボタン: 押せば、いつでも確定して次へ（測らずに進む）。Enter が滞在時間のキーになっている間は、ボタンから Enter の印を外す */
function stayConfirmLabel() {
  const b = $('#btnConfirm'); if (!b) return;
  const holds = stayHolds(), kbd = b.querySelector('kbd');
  if (kbd) kbd.classList.toggle('hidden', holds);
  b.title = holds ? t('stay_confirm_tip') : '';
}
function stayInMode() { return !!(S.cur && ST.mode === S.cur.id && ST.id === S.cur.id); }
/* Enter（stayKey と、欄の中の Enter から）: 次の段へ進む。はじめの Enter は、滞在時間の入力に入るだけ（時刻は入れない） */
function stayEnter() {
  if (!stayHolds() || ST.going) return;
  if (!stayInMode()) { stayEnterMode(); return; }
  const h = ST.hit;
  if (h && h.f === 'end' && ST.rows[h.i]) { stayFocusCens(h.i); return; }      // 退出を入れた直後: その通過の打ち切りの欄へ
  if (stayStep().step === 'entries') { stayFocusEntries(); return; }
  if (h && h.f === 'cens') { ST.hit = null; if (document.activeElement && document.activeElement.blur) document.activeElement.blur(); renderManual(); return; }      // 打ち切りを確定した。足した行が残っている: 次の Enter が、その行の侵入（この Enter では、時刻を入れない）
  if (stayHasVideo()) manualStamp();      // 動画がまだ出ていない間（変換中など）は、何もしない
}
/* 打ち切りの欄へ移る（色を付けて、↑ ↓ で 0 / 1 を変えられるようにする）。ここでの Enter が「確定して、次へ（侵入回数の欄か、足した行）」 */
function stayFocusCens(i) {
  ST.hit = { i, f: 'cens' };
  renderManual();
  stayRefocusCens();
  renderStayHint();
}
function stayRefocusCens() {
  const h = ST.hit; if (!h || h.f !== 'cens') return;
  const sel = document.querySelector(`#stManual select[data-f=cens][data-i="${h.i}"]`);
  if (sel) sel.focus();
}
/* 打ち切りを決める（↑ ↓ と、プルダウン）。その欄を、いまの欄にする */
function staySetCens(i, v) {
  const r = ST.rows[i]; if (!r) return;
  r.cens = v ? 1 : 0;
  ST.hit = { i, f: 'cens' };
  manualChanged();
  stayRefocusCens();
  renderStayHint();
}
/* 滞在時間の入力に入る: 欄に印を付けて見える所へ出し、種を確定する（まだのとき・変えたとき。次の動画へは進まない） */
function stayEnterMode() {
  ST.mode = S.cur.id; ST.hit = null;
  renderStay();
  const box = $('#stayBox');
  try { box.scrollIntoView({ block: 'nearest' }); } catch (e) { /* 動かせなくてもよい */ }
  box.classList.remove('st-flash'); void box.offsetWidth; box.classList.add('st-flash');
  setTimeout(() => box.classList.remove('st-flash'), 1300);
  if (S.sel.length && !S.busy && (S.dirty || S.cur.status !== 'verified')) confirmAndNext({ noAdvance: true });
}
/* 侵入回数の欄へ移る（色を付けて、数を打てるようにする）。ここでの Enter が「次の動画へ」 */
function stayFocusEntries(key) {
  const keys = manualEntryKeys();
  ST.hit = { ent: key != null ? key : keys[0] };
  renderManual();
  const inp = [...document.querySelectorAll('#stManual input.st-ent')].find(x => x.dataset.ent === ST.hit.ent);
  if (inp) { try { $('#stayBox').scrollIntoView({ block: 'nearest' }); } catch (e) { /* 動かせなくてもよい */ } inp.focus(); inp.select(); }
  renderStayHint();
}
/* 次の動画へ: 入力を保存し、種を確定して（まだなら）、進む */
async function stayGoNext() {
  if (ST.going) return;
  ST.going = true;
  try {
    await manualFlush();
    if (!S.cur || S.busy || !S.cur.kind) return;
    if (S.sel.length && !S.picked.size && (S.dirty || S.cur.status !== 'verified')) {
      await confirmAndNext({ noAdvance: true });        // 確定だけをして、進むのはこの下で（「確定したら次へ進む」を外してあっても進む）
      if (S.cur.status !== 'verified') return;          // 保存に失敗したら動かない
    }
    if (S.cur.status === 'verified') await advanceAfterConfirm(); else goStep(1);
  } finally { ST.going = false; }
}
/* 右の欄で種を選び直したとき（judge.js の toggleSpecies が呼ぶ）: 通過の種の欄と、侵入回数の欄を、いまの種に合わせる */
function staySpeciesChanged() { if (ST.panel && S.cur && ST.id === S.cur.id) renderManual(); else stayConfirmLabel(); }

// ---------- 読み込み（動画を開いたとき） ----------
async function stayOpen(d) {
  manualFlush();
  if (AE.on) areaEditClose();
  ST.id = d.id; ST.kind = d.kind; ST.area = null; ST.loaded = []; ST.hit = null; ST.mode = null;
  manualLoad(null);
  stayConfirmLabel();
  renderStay(); drawBoxes();
  if (!ST.panel) return;
  try {
    await AE.chain;                                      // 前の動画で直した有効範囲の保存が済んでから読む
    if (ST.id !== d.id) return;
    const r = await api(`/api/items/${d.id}/stay`);
    if (ST.id !== d.id) return;
    ST.area = r.area || null; ST.loaded = r.species || [];
    manualLoad(r.manual);
  } catch (e) { if (ST.id === d.id) toast(e.message, 'error'); }
  renderStay(); drawBoxes();
}
/* ほかの対象へ移る前（openItem が呼ぶ）。有効範囲は変えるたびに保存してあるので、止めない。描きかけ（閉じていない多角形）は保存しないので、知らせる */
function stayCanLeave() {
  if (AE.on) areaEditEnd();
  manualFlush();
  return true;
}

// ---------- 有効範囲: 描く・直す ----------
function aeRect() { return mediaRect(); }
function aeScr(p, r) { return [r.x + p[0] * r.w, r.y + p[1] * r.h]; }
function aePos(e) {
  const r = aeRect(); if (!r) return null;
  const rect = $('#overlay').getBoundingClientRect();
  const px = e.clientX - rect.left, py = e.clientY - rect.top;
  const cl = v => Math.min(1, Math.max(0, v));
  return { px, py, r, n: [cl((px - r.x) / r.w), cl((py - r.y) / r.h)] };
}
function aeClone(p) { return p ? p.map(([x, y]) => [x, y]) : null; }
function aeSnap() { return { poly: aeClone(AE.poly), drawing: AE.drawing, pts: aeClone(AE.pts) || [], fresh: AE.fresh }; }
function aePush(before) { AE.undo.push(before || aeSnap()); if (AE.undo.length > 200) AE.undo.shift(); AE.redo = []; }
function aeRestore(s) { AE.poly = aeClone(s.poly); AE.drawing = s.drawing; AE.pts = aeClone(s.pts) || []; AE.fresh = !!s.fresh; AE.sel = -1; AE.hover = -1; AE.drag = null; aeChanged(); }
function areaUndo() { if (!AE.on || !AE.undo.length) return; AE.redo.push(aeSnap()); aeRestore(AE.undo.pop()); }
function areaRedo() { if (!AE.on || !AE.redo.length) return; AE.undo.push(aeSnap()); aeRestore(AE.redo.pop()); }
/* 多角形が変わった: 描き直して、閉じた多角形があれば保存する（少し待って。ドラッグの途中では呼ばない） */
function aeChanged() {
  aeButtons(); drawBoxes();
  if (AE.poly && !AE.drawing && AE.poly.length >= 3) { clearTimeout(AE.saveTimer); AE.saveTimer = setTimeout(areaQueueSave, 300); aeStatus(); }
}
function aeStatus() {
  const el = $('#aeStatus'); if (!el) return;
  el.textContent = AE.drawing ? t('ae_st_drawing') : (AE.pending || AE.saveTimer ? t('stay_saving') : (AE.savedAt ? t('ae_st_saved') : ''));
}
function aeButtons() {
  const q = id => $('#' + id);
  if (!q('areaTools')) return;
  q('aeUndo').disabled = !AE.undo.length; q('aeRedo').disabled = !AE.redo.length;
  q('aeDel').disabled = AE.drawing ? !AE.pts.length : !(AE.poly && AE.sel >= 0 && AE.poly.length > 3);
  const h = q('stAeHint'); if (h) h.textContent = t(AE.drawing ? 'ae_hint_draw' : 'ae_hint_edit');      // 右の欄の説明（描いている間と、直している間で違う）
  if (AE.on) $('#overlay').style.cursor = AE.drawing ? 'crosshair' : 'default';
  aeStatus();
}
function areaEditStart() {
  if (!S.cur || ST.id !== S.cur.id || !aeRect()) { toast(t('stay_area_need_media'), 'error'); return; }
  if (typeof BE !== 'undefined' && BE.on) boxEditEnd(false);
  const pl = player(); if (pl && !pl.classList.contains('hidden') && pl.src && !pl.paused) pl.pause();
  clearTimeout(AE.linger); AE.linger = null;
  AE.on = true; AE.undo = []; AE.redo = []; AE.sel = -1; AE.hover = -1; AE.drag = null; AE.mouse = null; AE.pts = []; AE.savedAt = 0;
  AE.target = ST.area ? ST.area.item_id : null;
  if (ST.area && ST.area.polygon && ST.area.polygon.length >= 3) { AE.poly = aeClone(ST.area.polygon); AE.drawing = false; AE.fresh = false; }      // もうある有効範囲の頂点を直す（描いたコマは、そのまま）
  else { AE.poly = null; AE.drawing = true; AE.fresh = true; }                                                                               // 新しく描く（いま見ているコマのものになる）
  $('#overlay').classList.add('editing');
  $('#areaTools').classList.remove('hidden');
  aeButtons(); renderStay(); drawBoxes();
}
/* 編集を閉じる（保存はしない。画面を元に戻すだけ）。linger: クリックで閉じた直後は、重ね描きがしばらくクリックを受けたままにする
  （続けて押したクリックが下の動画に届いて、再生が始まらないように） */
function areaEditClose(linger) {
  clearTimeout(AE.saveTimer); AE.saveTimer = null;
  AE.on = false; AE.poly = null; AE.drawing = false; AE.pts = []; AE.drag = null; AE.undo = []; AE.redo = []; AE.fresh = false; AE.mouse = null;
  const cv = $('#overlay');
  clearTimeout(AE.linger); AE.linger = null;
  const done = () => { AE.linger = null; if (!AE.on && !(typeof BE !== 'undefined' && BE.on)) { cv.classList.remove('editing'); cv.style.cursor = ''; } };
  if (linger) { cv.style.cursor = 'default'; AE.linger = setTimeout(done, 450); } else done();
  $('#areaTools').classList.add('hidden');
  renderStay(); drawBoxes();
}
/* 編集を終える: 保存を待っているものがあれば、いま送ってから閉じる。閉じていない多角形（描きかけ）は保存しないので、知らせる。返り値は、保存が済むのを待てる Promise */
function areaEditEnd() {
  if (!AE.on) return AE.chain;
  if (AE.drawing && AE.pts.length) toast(t('stay_area_unfinished'));
  if (AE.saveTimer) areaQueueSave();
  areaEditClose();
  return AE.chain;
}
function areaRedraw() {      // D: はじめから描く（閉じるまで、前のものは残る）
  if (!AE.on) return;
  if (AE.saveTimer) areaQueueSave();
  aePush();
  AE.poly = null; AE.drawing = true; AE.pts = []; AE.sel = -1; AE.fresh = true;
  aeButtons(); drawBoxes();
}
function areaClose() {      // 描いている多角形を閉じる。閉じた時点で保存して、描くのを終える
  if (!AE.drawing || AE.pts.length < 3) return false;
  AE.poly = AE.pts; AE.pts = []; AE.drawing = false; AE.sel = -1;
  areaQueueSave();
  areaEditClose(true);
  return true;
}
function aeHitVertex(pos, pts) {
  let best = -1, bd = AE_HIT_V;
  (pts || []).forEach((p, i) => { const [x, y] = aeScr(p, pos.r); const d = Math.hypot(x - pos.px, y - pos.py); if (d <= bd) { bd = d; best = i; } });
  return best;
}
function aeMidpoints(pts, r) {
  const out = [];
  for (let i = 0; i < pts.length; i++) {
    const a = pts[i], b = pts[(i + 1) % pts.length];
    const [ax, ay] = aeScr(a, r), [bx, by] = aeScr(b, r);
    if (Math.hypot(bx - ax, by - ay) >= AE_MID_MIN) out.push({ i, sx: (ax + bx) / 2, sy: (ay + by) / 2, n: [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2] });
  }
  return out;
}
function aeHitMid(pos) {
  if (!AE.poly) return null;
  let best = null, bd = 8;
  aeMidpoints(AE.poly, pos.r).forEach(mp => { const d = Math.hypot(mp.sx - pos.px, mp.sy - pos.py); if (d <= bd) { bd = d; best = mp; } });
  return best;
}
function aeHitEdge(pos) {
  const pts = AE.poly;
  if (!pts || pts.length < 2) return null;
  let best = null, bd = AE_HIT_E;
  for (let i = 0; i < pts.length; i++) {
    const [ax, ay] = aeScr(pts[i], pos.r), [bx, by] = aeScr(pts[(i + 1) % pts.length], pos.r);
    const dx = bx - ax, dy = by - ay, L2 = dx * dx + dy * dy;
    let k = L2 ? ((pos.px - ax) * dx + (pos.py - ay) * dy) / L2 : 0;
    k = Math.max(0, Math.min(1, k));
    const qx = ax + k * dx, qy = ay + k * dy, d = Math.hypot(qx - pos.px, qy - pos.py);
    if (d < bd) { bd = d; best = { i, n: [Math.min(1, Math.max(0, (qx - pos.r.x) / pos.r.w)), Math.min(1, Math.max(0, (qy - pos.r.y) / pos.r.h))] }; }
  }
  return best;
}
function areaDown(e) {
  if (!AE.on || e.button !== 0 || AE.drawing) return;      // 描いている間は click で点を置く
  const pos = aePos(e); if (!pos || !AE.poly) return;
  e.preventDefault();
  const vi = aeHitVertex(pos, AE.poly);
  if (vi >= 0) { AE.sel = vi; AE.drag = { i: vi, moved: false, before: aeSnap() }; aeButtons(); drawBoxes(); return; }
  const mp = aeHitMid(pos) || aeHitEdge(pos);      // 辺の中点の ○ か、辺の上: そこに頂点を足して、そのまま動かせる
  if (mp) {
    const before = aeSnap();
    AE.poly.splice(mp.i + 1, 0, mp.n); AE.sel = mp.i + 1;
    AE.drag = { i: AE.sel, moved: true, before };
    aeButtons(); drawBoxes(); return;
  }
  AE.sel = -1; aeButtons(); drawBoxes();
}
function areaMove(e) {
  if (!AE.on) return;
  const pos = aePos(e); if (!pos) return;
  if (AE.drawing) { AE.mouse = [pos.px, pos.py]; drawBoxes(); return; }
  if (AE.drag) { AE.poly[AE.drag.i] = pos.n; AE.drag.moved = true; drawBoxes(); return; }
  if (e.target !== $('#overlay')) return;
  let hover = -1, cur = 'default';
  if (AE.poly) { hover = aeHitVertex(pos, AE.poly); if (hover >= 0) cur = 'move'; else if (aeHitMid(pos) || aeHitEdge(pos)) cur = 'cell'; }
  $('#overlay').style.cursor = cur;
  if (hover !== AE.hover) { AE.hover = hover; drawBoxes(); }
}
function areaUp() {
  if (!AE.on || !AE.drag) return;
  const d = AE.drag; AE.drag = null;
  if (d.moved) { aePush(d.before); aeChanged(); } else { aeButtons(); drawBoxes(); }
}
function areaClick(e) {
  if (!AE.on || !AE.drawing) return;
  const pos = aePos(e); if (!pos) return;
  if (AE.pts.length >= 3 && aeHitVertex(pos, [AE.pts[0]]) === 0) { areaClose(); return; }
  const last = AE.pts[AE.pts.length - 1];
  if (last) { const [lx, ly] = aeScr(last, pos.r); if (Math.hypot(lx - pos.px, ly - pos.py) < 3) return; }      // 同じ所の続けてのクリック（ダブルクリックの 2 回目）は足さない
  aePush();
  AE.pts.push(pos.n);
  aeButtons(); drawBoxes();
}
function areaDbl() { if (AE.on && AE.drawing && AE.pts.length >= 3) areaClose(); }
function areaCtx(e) {
  if (!AE.on) return;
  e.preventDefault(); e.stopPropagation();
  if (AE.drawing) { if (AE.pts.length) { aePush(); AE.pts.pop(); aeButtons(); drawBoxes(); } return; }
  const pos = aePos(e); if (!pos || !AE.poly) return;
  const vi = aeHitVertex(pos, AE.poly);
  if (vi >= 0) areaDeleteVertex(vi);
}
function areaDeleteVertex(i) {
  if (!AE.on) return;
  if (AE.drawing) { if (AE.pts.length) { aePush(); AE.pts.pop(); aeButtons(); drawBoxes(); } return; }
  if (i == null) i = AE.sel;
  if (!AE.poly || i < 0 || i >= AE.poly.length) return;
  if (AE.poly.length <= 3) { toast(t('stay_area_few'), 'error'); return; }
  aePush();
  AE.poly.splice(i, 1); AE.sel = -1; AE.hover = -1;
  aeChanged();
}
/* いまの多角形の保存を、列に入れる（送るのは 1 つずつ順に）。
   頂点を直しただけ: いまの記録（AE.target）の頂点だけを替える。描いたコマは、そのまま。
   新しく描いた・描き直した（AE.fresh）: いま見ている対象・コマのものとして保存し、その地点に前からあったものと置き換える（1 つの地点に 1 つ） */
function areaQueueSave() {
  clearTimeout(AE.saveTimer); AE.saveTimer = null;
  if (!AE.on || !AE.poly || AE.drawing || AE.poly.length < 3 || !S.cur || ST.id !== S.cur.id) return AE.chain;
  const cur = S.cur.id, v = player(), img = $('#photo');
  const polygon = AE.poly.map(([x, y]) => [+x.toFixed(5), +y.toFixed(5)]);
  const isVideo = S.cur.kind === 'video' && !v.classList.contains('hidden') && v.src;
  const frame = { t_sec: isVideo ? +(v.currentTime || 0).toFixed(3) : null, fps: P.fps || null, width: isVideo ? v.videoWidth : img.naturalWidth, height: isVideo ? v.videoHeight : img.naturalHeight };
  let job;
  if (AE.fresh || AE.target == null) {
    job = { cur, target: cur, full: true, body: Object.assign({ polygon, replace: (AE.target != null && AE.target !== cur) ? AE.target : null }, frame) };
    AE.target = cur; AE.fresh = false;                 // ここからは、いま保存する記録の頂点を直す
  } else job = { cur, target: AE.target, body: Object.assign({ polygon, polygon_only: true }, AE.target === cur ? frame : {}) };
  // 返事を待たずに、画面の有効範囲を新しいものにしておく（閉じたあと、輪郭が一瞬消えないように）
  ST.area = Object.assign({ n_candidates: 1 }, ST.area, { polygon, item_id: job.target, own: job.target === cur },
    job.full ? { name: S.cur.name, rel_path: S.cur.rel_path, width: frame.width, height: frame.height } : {});
  AE.pending++; aeStatus();
  AE.chain = AE.chain.then(() => areaSend(job)).then(() => { AE.pending--; aeStatus(); });
  return AE.chain;
}
async function areaSend(job) {
  try {
    const r = await api(`/api/items/${job.target}/area`, job.body);
    if (S.cur && S.cur.id === job.cur && ST.id === job.cur) {
      if (job.target === job.cur) S.cur.area_state = 1;
      if (AE.pending <= 1) {                           // あとの保存が待っているときは、そちらの方が新しいので、画面のものを戻さない
        ST.area = Object.assign({}, r.area, { own: r.area.item_id === job.cur });
        if (!AE.on) { renderStayArea(); drawBoxes(); }
      }
    }
    stayPatchRow(job.target, { area_state: 1 });
    if (r.replaced != null) stayPatchRow(r.replaced, { area_state: 0 });
    AE.savedAt = Date.now();
    if (job.full) toast(tf('stay_area_saved', { n: r.n_videos }));      // 描いて閉じたとき（描き終えたことが分かるように）。頂点を直したときは、下の「保存済み」だけ
  } catch (e) { toast(e.message, 'error'); }
}
async function areaDelete() {      // この地点の有効範囲を消す（どの動画を見ているときでも）
  if (!S.cur || !ST.area) return;
  if (!await confirmModal(t('stay_area_delete'), `<div>${esc(t('stay_area_delete_q'))}</div>`, t('stay_area_delete'), true)) return;
  const cur = S.cur.id, src = ST.area.item_id;
  if (AE.on) areaEditClose();
  try {
    await AE.chain;
    await api(`/api/items/${src}/area`, { delete: true });
    stayPatchRow(src, { area_state: 0 });
    if (S.cur && S.cur.id === cur) {
      if (src === cur) S.cur.area_state = 0;
      const d = await api(`/api/items/${cur}/stay`);      // ほかにもあれば（持ち寄りで入ったものなど）、それに替わる
      if (S.cur && S.cur.id === cur) ST.area = d.area || null;
    }
    toast(t('stay_area_deleted'));
    renderStay(); drawBoxes();
  } catch (e) { toast(e.message, 'error'); }
}
function areaKey(e) {      // 有効範囲を描いている・直している間のキー（ほかの操作より先に取る）
  if (!AE.on || inInput(e) || modalOpen()) return;
  const k = e.key, ctrl = e.ctrlKey || e.metaKey;
  const take = () => { e.preventDefault(); e.stopPropagation(); };
  if (ctrl && !e.altKey && k.toLowerCase() === 'z') { take(); if (e.shiftKey) areaRedo(); else areaUndo(); return; }
  if (ctrl && !e.altKey && k.toLowerCase() === 'y') { take(); areaRedo(); return; }
  if (ctrl || e.altKey) return;
  if (k === 'Enter' && !e.shiftKey) { take(); if (AE.drawing) { if (!areaClose()) toast(t('stay_area_few'), 'error'); } else areaEditEnd(); }      // 描いている間は閉じる（= 保存）、直している間は終える
  else if (k === 'Escape') { take(); areaEditEnd(); }                                                                                              // 終える（描きかけは捨てる。閉じた多角形は、もう保存してある）
  else if (k === 'Delete' || k === 'Backspace') { take(); areaDeleteVertex(); }
  else if (k.toLowerCase() === 'd') { take(); areaRedraw(); }
}

/* 重ね描き（player.js の drawBoxes が、検出枠の前に呼ぶ）。輪郭は、暗い縁の上に色の線（areaColor）。直している間は、薄く塗って、頂点と辺の中点の ○ を出す */
function aePath(ctx, pts, r, open) {
  ctx.beginPath();
  pts.forEach((p, i) => { const [x, y] = aeScr(p, r); if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y); });
  if (!open) ctx.closePath();
}
function stayDraw(ctx, r) {
  ctx.save();
  ctx.lineJoin = 'round'; ctx.setLineDash([]);
  const col = areaColor();
  const line = (w) => { ctx.lineWidth = w + 2.5; ctx.strokeStyle = 'rgba(0,0,0,.7)'; ctx.stroke(); ctx.lineWidth = w; ctx.strokeStyle = col; ctx.stroke(); };      // 暗い縁の上に色の線（明るい背景でも、暗い背景でも見えるように）
  if (AE.on) {
    if (AE.poly && !AE.drawing) {
      aePath(ctx, AE.poly, r); ctx.fillStyle = col + '2b'; ctx.fill();
      line(3);
      aeMidpoints(AE.poly, r).forEach(mp => { ctx.beginPath(); ctx.arc(mp.sx, mp.sy, 4, 0, Math.PI * 2); ctx.fillStyle = 'rgba(255,255,255,0.9)'; ctx.fill(); ctx.lineWidth = 1.5; ctx.strokeStyle = '#222'; ctx.stroke(); });
      AE.poly.forEach((p, i) => {
        const [x, y] = aeScr(p, r), sel = i === AE.sel, hv = i === AE.hover;
        ctx.beginPath(); ctx.arc(x, y, (sel || hv) ? 7 : 5.5, 0, Math.PI * 2);
        ctx.fillStyle = sel ? '#fff' : col; ctx.fill();
        ctx.lineWidth = hv ? 2.5 : 1.5; ctx.strokeStyle = sel ? col : '#fff'; ctx.stroke();
        ctx.beginPath(); ctx.arc(x, y, ((sel || hv) ? 7 : 5.5) + 1.5, 0, Math.PI * 2); ctx.lineWidth = 1; ctx.strokeStyle = 'rgba(0,0,0,.7)'; ctx.stroke();
      });
    }
    if (AE.drawing && AE.pts.length) {
      const pts = AE.pts;
      if (pts.length > 1) { aePath(ctx, pts, r, true); line(3); }
      if (AE.mouse) {
        const [x0, y0] = aeScr(pts[pts.length - 1], r);
        ctx.beginPath(); ctx.moveTo(x0, y0); ctx.lineTo(AE.mouse[0], AE.mouse[1]);
        ctx.lineWidth = 3.5; ctx.strokeStyle = 'rgba(0,0,0,.6)'; ctx.stroke();
        ctx.setLineDash([5, 4]); ctx.strokeStyle = col; ctx.lineWidth = 2; ctx.stroke(); ctx.setLineDash([]);
      }
      pts.forEach(p => { const [x, y] = aeScr(p, r); ctx.beginPath(); ctx.arc(x, y, 5.5, 0, Math.PI * 2); ctx.fillStyle = col; ctx.fill(); ctx.lineWidth = 1.5; ctx.strokeStyle = '#fff'; ctx.stroke(); ctx.beginPath(); ctx.arc(x, y, 7, 0, Math.PI * 2); ctx.lineWidth = 1; ctx.strokeStyle = 'rgba(0,0,0,.7)'; ctx.stroke(); });
      if (pts.length >= 3) { const [fx, fy] = aeScr(pts[0], r); ctx.beginPath(); ctx.arc(fx, fy, 11, 0, Math.PI * 2); ctx.strokeStyle = '#fff'; ctx.lineWidth = 2; ctx.stroke(); }
    }
  } else if (ST.panel && ST.area && S.cur && ST.id === S.cur.id && S.settings.stay_show_area !== false && (ST.area.polygon || []).length >= 3) {
    aePath(ctx, ST.area.polygon, r);
    line(3);
  }
  ctx.restore();
}

// ---------- 滞在時間の手動計測 ----------
function manualTime() {      // 記録する時刻（秒）: 再生器の位置。再生中でも、止めてコマ送りしたあとでも
  const v = player();
  const dur = v.duration || P.duration || 0, tt = v.currentTime || 0;
  return Math.round(Math.max(0, dur ? Math.min(tt, dur) : tt) * 100) / 100;
}
function manualBlank() { return { start: null, end: null, cens: 0, sp: '', note: '' }; }
function manualStarted(r) { return r.start != null || r.end != null; }
/* 侵入回数の欄の名前: 種が 1 つまでなら ''（その動画の種）。2 種以上なら、種のコードごと */
function manualEntryKeys() { const sp = staySpecies(); return sp.length >= 2 ? sp : ['']; }
function manualRowKey(r) { const sp = staySpecies(); return sp.length >= 2 ? (sp.includes(r.sp) ? r.sp : sp[0]) : ''; }
function manualCount(key) { return ST.rows.filter(r => manualStarted(r) && manualRowKey(r) === key).length; }
function manualLoad(d) {
  clearTimeout(ST.timer); ST.timer = null;
  ST.rows = ((d && d.passes) || []).map(r => ({ start: r.start_sec ?? null, end: r.end_sec ?? null, cens: r.censored ? 1 : 0, sp: r.species || '', note: r.note || '' }));
  ST.entries = Object.assign({}, (d && d.entries) || {});
  ST.entTouched = {};
  manualNormEntries();
  Object.keys(ST.entries).forEach(k => { if (ST.entries[k] !== manualCount(k)) ST.entTouched[k] = true; });      // 通過の数と違う値が保存してあれば、人が直したもの（自動では変えない）
  ST.dirty = false; ST.savedAt = d ? (d.measured_at || '') : ''; ST.flash = '';
  if (ST.kind === 'video' && !ST.rows.length) ST.rows.push(manualBlank());      // 入力の行を 1 つ出しておく（空の行は保存しない）
}
/* 種の数が変わったとき（1 種 ↔ 2 種以上）に、侵入回数の入れ先を合わせる。1 種のときの値（''）は、2 種以上になったら、はじめの種のものにする。逆も同じ */
function manualNormEntries() {
  const sp = staySpecies(), e = ST.entries, tch = ST.entTouched;
  if (sp.length >= 2) {
    if (e[''] != null && !sp.some(c => e[c] != null)) { e[sp[0]] = e['']; if (tch['']) tch[sp[0]] = true; }
    delete e['']; delete tch[''];
    Object.keys(e).forEach(k => { if (!sp.includes(k)) { delete e[k]; delete tch[k]; } });      // 外した種の分は持たない
  } else {
    const keys = Object.keys(e).filter(k => k !== '');
    if (!keys.length) return;
    if (e[''] == null) { const k = (sp.length && e[sp[0]] != null) ? sp[0] : keys[0]; e[''] = e[k]; if (tch[k]) tch[''] = true; }
    keys.forEach(k => { delete e[k]; delete tch[k]; });
  }
}
/* 侵入回数を、測った通過の数に合わせる（人が直した欄は変えない。通過が 1 つもなければ、自動で入れた値は空に戻す） */
function manualAutoEntries() {
  for (const k of manualEntryKeys()) {
    if (ST.entTouched[k]) continue;
    const n = manualCount(k);
    if (n > 0) ST.entries[k] = n; else delete ST.entries[k];
  }
}
function manualFlash(s) { ST.flash = s; clearTimeout(ST.flashTimer); ST.flashTimer = setTimeout(() => { ST.flash = ''; renderStayChip(); }, 3000); renderStayChip(); }
/* いまの再生位置を、通過 i の侵入（f = 'start'）か退出（'end'）に入れて、その欄に色を付ける（ST.hit）。
   侵入を入れたときは、動画が止まっていれば再生を始める（止めて侵入のコマを決めてから押し、そのまま退出を待てるように） */
function manualStampCell(i, f) {
  if (!ST.panel || !stayHasVideo()) return false;
  const r = ST.rows[i]; if (!r) return false;
  const tt = manualTime();
  r[f] = tt;
  if (f === 'start') {
    const sp = staySpecies();
    if (sp.length >= 2 && !sp.includes(r.sp)) r.sp = sp[0];
    manualAutoEntries();
    manualFlash(tf('stay_rec_in', { t: tt.toFixed(2) }));
    const v = player(), dur = v.duration || P.duration || 0;
    if (v.paused && !(dur && (v.currentTime || 0) >= dur - 0.05)) togglePlay();      // 動画の終わりで止まっているときは、始めない（先頭から流れ直してしまう）
  } else manualFlash(r.start != null ? tf('stay_rec_out', { t: tt.toFixed(2), d: (r.end - r.start).toFixed(2) }) : tf('stay_rec_out_only', { t: tt.toFixed(2) }));
  ST.hit = { i, f };
  manualChanged();
  return true;
}
/* Enter の順での記録: 侵入だけ記録した通過があれば、その退出。なければ、空の行の侵入。
   空の行がなければ、何もしない（そのときの Enter は、侵入回数の欄へ移る。stayEnter） */
function manualStamp() {
  const st = stayStep();
  if (st.step === 'entries') return false;
  return manualStampCell(st.i, st.step === 'out' ? 'end' : 'start');
}
function manualChanged() {
  ST.dirty = true; renderManual();
  clearTimeout(ST.timer); ST.timer = setTimeout(() => manualSave(), 700);
}
/* 表を作り直さずに、変わったことだけを記す（0.7 秒後に保存）。侵入回数の欄用: 作り直すと欄が入れ替わってフォーカスが外れ、↑ ↓ を続けて押せなくなる */
function manualTouch() {
  ST.dirty = true; manualStatus();
  clearTimeout(ST.timer); ST.timer = setTimeout(() => manualSave(), 700);
}
/* 侵入回数を 1 つ上げる・下げる（↑ ↓）。押すたびに変わる。空の欄は、↑ で 1、↓ で 0。欄に打ちかけの数があれば、そこから */
function stayStepEntries(key, d) {
  const inp = [...document.querySelectorAll('#stManual input.st-ent')].find(x => x.dataset.ent === key);
  let cur = (inp && inp.value !== '') ? parseInt(inp.value, 10) : ST.entries[key];
  if (cur == null || isNaN(cur)) cur = d > 0 ? 0 : 1;
  const v = Math.max(0, Math.min(9999, cur + d));
  ST.entries[key] = v; ST.entTouched[key] = true;
  if (inp) { inp.value = v; if (document.activeElement !== inp) inp.focus(); }
  manualTouch();
}
function manualBody() {
  manualNormEntries();
  const multi = staySpecies().length >= 2, entries = {};
  manualEntryKeys().forEach(k => { if (ST.entries[k] != null && ST.entries[k] !== '') entries[k] = ST.entries[k]; });
  return { passes: ST.rows.filter(manualStarted).map(r => ({ start_sec: r.start, end_sec: r.end, censored: r.cens, species: multi ? manualRowKey(r) : (r.sp || null), note: r.note })),
    entries, area_item_id: ST.area ? ST.area.item_id : null };
}
async function manualSave() {
  const id = ST.id;
  if (!id || !ST.dirty) return;
  clearTimeout(ST.timer); ST.timer = null;
  const body = manualBody();
  ST.dirty = false; ST.saving = true;
  manualStatus();
  try {
    const d = await api(`/api/items/${id}/stay`, body);
    if (ST.id === id) ST.savedAt = (d.manual && d.manual.measured_at) || '';
    if (S.cur && S.cur.id === id) { S.cur.stay_state = d.stay_state; S.cur.stay_sec = d.stay_sec; }
    stayPatchRow(id, { stay_state: d.stay_state, stay_sec: d.stay_sec });
  } catch (e) { if (ST.id === id) ST.dirty = true; toast(`${t('stay_save_fail')}: ${e.message}`, 'error'); }
  finally { ST.saving = false; manualStatus(); }
}
function manualFlush() { if (ST.dirty && ST.id) return manualSave(); return Promise.resolve(); }
function manualStatusText() { return ST.saving ? t('stay_saving') : (ST.dirty ? t('stay_unsaved') : (ST.savedAt ? `${t('stay_saved_at')} ${ST.savedAt.replace('T', ' ').slice(11, 16)}` : '')); }
function manualStatus() { const el = $('#mnStatus'); if (el) el.textContent = manualStatusText(); }
function manualUnion(rows) {
  const iv = rows.filter(r => r.start != null && r.end != null && r.end > r.start).map(r => [r.start, r.end]).sort((a, b) => a[0] - b[0]);
  let tot = 0, c = null;
  for (const [a, b] of iv) { if (!c || a > c[1]) { if (c) tot += c[1] - c[0]; c = [a, b]; } else c[1] = Math.max(c[1], b); }
  if (c) tot += c[1] - c[0];
  return tot;
}
function manualFilled() { return ST.rows.some(manualStarted); }
function manualHasData() { return manualFilled() || Object.keys(ST.entries).some(k => ST.entries[k] != null && ST.entries[k] !== ''); }
/* 侵入なしで次の動画へ（Shift+Enter と、「侵入なし → 次へ」のボタン）: 入力した時刻を消し、侵入回数を 0 にして、種を確定して次の動画へ。
   侵入と退出の両方が入った通過があるときだけ、消してよいかを訊く（間違えて押した Enter の侵入だけなら、訊かずに消す） */
async function manualNoEntry() {
  if (!stayHasVideo() || ST.going) return;
  const done = ST.rows.filter(r => r.start != null && r.end != null).length;
  if (done && !await confirmModal(t('stay_none_btn'), `<div>${esc(tf('stay_none_q', { n: done }))}</div>`, t('stay_none_ok'), true)) return;
  if (!stayHasVideo()) return;
  const v = player(); if (!v.paused) v.pause();
  ST.rows = [manualBlank()]; ST.entries = {}; ST.entTouched = {}; ST.hit = null; ST.flash = '';
  manualEntryKeys().forEach(k => { ST.entries[k] = 0; ST.entTouched[k] = true; });
  ST.dirty = true;
  renderManual();
  await manualSave();
  toast(`${S.cur.name}: ${t('stay_none_toast')}`);
  await stayGoNext();
}
async function manualClear() {      // 入力をクリア: 記録も消して「未計測」に戻す
  if (!manualHasData()) { toast(t('stay_empty')); return; }
  if (!await confirmModal(t('stay_clear'), `<div>${esc(t('stay_clear_q'))}</div>`, t('stay_clear'), true)) return;
  ST.rows = [manualBlank()]; ST.entries = {}; ST.entTouched = {}; ST.hit = null; ST.dirty = true;
  await manualSave();
  renderManual();
  toast(t('stay_cleared'));
}
/* キー（app.js の onKey から。入力欄の中と、窓が開いている間は来ない）。取ったら true。
   「滞在時間」を出している間に動物を選んだ動画（stayHolds）でだけ、Enter = 次の段へ（侵入 → 退出 → 侵入回数 → 次の動画）、Shift+Enter = 侵入なしで次の動画へ。
   それ以外では取らない（いつもの「確定して次へ」）。ほかのキーの意味は変えない（↑ ↓ は、打ち切りの欄に色が付いている間だけ、その値を変える） */
function stayKey(e) {
  if (!ST.panel || e.ctrlKey || e.metaKey || e.altKey) return false;
  // 打ち切りの欄に色が付いている間（Enter で来た所）の ↑ ↓: 1 / 0 にする（欄からフォーカスが外れていても）
  if ((e.key === 'ArrowUp' || e.key === 'ArrowDown') && !e.shiftKey && stayInMode() && ST.hit && ST.hit.f === 'cens' && ST.rows[ST.hit.i]) { e.preventDefault(); staySetCens(ST.hit.i, e.key === 'ArrowUp' ? 1 : 0); return true; }
  // 侵入回数の欄に色が付いている間の ↑ ↓: 1 つ上げる・下げる（欄からフォーカスが外れていても。欄へ戻す）
  if ((e.key === 'ArrowUp' || e.key === 'ArrowDown') && !e.shiftKey && stayInMode() && ST.hit && ST.hit.ent != null) { e.preventDefault(); stayStepEntries(ST.hit.ent, e.key === 'ArrowUp' ? 1 : -1); return true; }
  if (e.key !== 'Enter') return false;
  if (!stayHolds()) return false;
  e.preventDefault();
  if (e.repeat) return true;                                    // 押しっぱなしでは進まない（侵入と退出が続けて入ってしまう）
  if (AE.on) { if (AE.drawing) return true; areaEditEnd(); }      // 有効範囲を直している途中なら、終えてから（描いている途中は、何もしない）
  if (e.shiftKey) manualNoEntry(); else stayEnter();
  return true;
}

/* 一覧の行を直す。値が変わらないときは、一覧を描き直さない（保存のたびにサムネイルがちらつかないように） */
function stayPatchRow(id, patch) {
  for (const [, page] of S.pages) { const r = page.find(x => x && x.id === id); if (r) { if (Object.keys(patch).every(k => r[k] === patch[k])) return; break; } }
  patchRow(Object.assign({ id }, patch));
}
// ---------- 一覧の行の印（2 行目の先頭。幅が狭くても切れないように）: 有効範囲を描いた対象（▱）と、滞在時間（計測済みの秒、侵入なし） ----------
function stayRowHtml(it) {
  let s = '';
  if (it.area_state) s += `<span class="st-mark area" title="${esc(t('stay_row_area_tip'))}">▱ ${esc(t('stay_row_area'))}</span> · `;
  if (it.stay_state === 1) s += `<span class="st-mark" title="${esc(t('stay_measure'))}">${esc(+it.stay_sec > 0 ? tf('stay_row', { x: (+it.stay_sec).toFixed(1) }) : t('stay_row_count'))}</span> · `;      // 滞在の秒がなければ（侵入回数だけ入れた）「侵入回数あり」
  else if (it.stay_state === 2) s += `<span class="st-mark none" title="${esc(t('stay_measure'))}">${esc(t('stay_row_none'))}</span> · `;
  return s;
}

// ---------- 右の欄 ----------
function stayColorHtml() { return `<label class="st-color" title="${esc(t('stay_area_color_tip'))}">${esc(t('stay_area_color'))} <input type="color" id="stColor" value="${esc(areaColor())}"></label>`; }
function stayAreaHtml() {
  const a = ST.area, hasMedia = !!(S.cur && ST.id === S.cur.id);
  if (AE.on) return `<div class="st-line"><b>${esc(t('stay_area'))}</b> <span class="info" id="stAeHint">${esc(t(AE.drawing ? 'ae_hint_draw' : 'ae_hint_edit'))}</span></div><div class="st-btns">${stayColorHtml()}</div>`;
  if (!a) return `<div class="st-line"><b>${esc(t('stay_area'))}</b> <span class="info">${esc(t('stay_area_none'))}</span></div>
    <div class="st-btns"><button id="stDraw" class="small primary" ${hasMedia ? '' : 'disabled'}>${esc(t('stay_area_draw'))}</button>${stayColorHtml()}</div>`;
  let warn = '';
  const v = player(), img = $('#photo');
  const mw = (!v.classList.contains('hidden') && v.videoWidth) || img.naturalWidth || 0, mh = (!v.classList.contains('hidden') && v.videoHeight) || img.naturalHeight || 0;
  if (!a.own && a.width && a.height && mw && mh && Math.abs((a.width / a.height) / (mw / mh) - 1) > 0.02) warn = `<div class="st-warn">${esc(t('stay_area_aspect'))}</div>`;
  const more = a.n_candidates > 1 ? paren(tf('stay_area_more', { n: a.n_candidates - 1 })) : '';
  const show = `<label class="chk" title="${esc(t('stay_area_show_tip'))}"><input type="checkbox" id="stShow" ${S.settings.stay_show_area !== false ? 'checked' : ''}> ${esc(t('stay_area_show'))}</label>${stayColorHtml()}`;
  return `<div class="st-line"><b>${esc(t('stay_area'))}</b> <span title="${esc(a.rel_path || '')}">${esc(tf(a.own ? 'stay_area_own' : 'stay_area_from', { name: a.name, n: a.polygon.length }))}${esc(more)}</span></div>${warn}
    <div class="st-btns"><button id="stDraw" class="small">${esc(t('stay_area_edit'))}</button><button id="stDelArea" class="small danger-outline">${esc(t('stay_area_delete'))}</button>${show}</div>`;
}
function renderStay() {
  const box = $('#stayBox'); if (!box) return;
  box.classList.toggle('hidden', !ST.panel);
  box.classList.toggle('st-mode', ST.panel && stayInMode());      // 滞在時間の入力に入っている間の印
  if (!ST.panel) { renderStayChip(); renderStayBand(); return; }
  renderStayArea();
  renderManual();
}
function renderStayArea() {      // 有効範囲の行だけ（計測の表は作り直さない。数値を打っている途中の欄を消さないため）
  const el = $('#stArea'); if (!el || !ST.panel) return;
  el.innerHTML = stayAreaHtml();
  const q = id => el.querySelector('#' + id);
  if (q('stDraw')) q('stDraw').onclick = areaEditStart;
  if (q('stDelArea')) q('stDelArea').onclick = areaDelete;
  if (q('stColor')) {      // 色: 選んでいる間も動画の上の輪郭に出し、決めたら設定に保存する
    q('stColor').oninput = () => { S.settings.stay_area_color = q('stColor').value; drawBoxes(); };
    q('stColor').onchange = () => { S.settings.stay_area_color = q('stColor').value; api('/api/settings', { stay_area_color: S.settings.stay_area_color }).catch(() => {}); q('stColor').blur(); drawBoxes(); };
  }
  if (q('stShow')) q('stShow').onchange = () => { S.settings.stay_show_area = q('stShow').checked; api('/api/settings', { stay_show_area: S.settings.stay_show_area }).catch(() => {}); q('stShow').blur(); drawBoxes(); };
}
/* 表の下の案内: 次の Enter で何が起きるか */
function stayHintText() {
  if (!stayHolds()) return t('stay_next_select');
  const ae = document.activeElement;
  if (ae && ae.classList && ae.classList.contains('st-ent')) return t('stay_next_go');
  if (!stayInMode()) return t('stay_next_mode');
  const h = ST.hit;
  if (h && h.f === 'cens' && ST.rows[h.i]) return t('stay_at_cens');
  if (h && h.f === 'end' && ST.rows[h.i]) return t('stay_next_cens');
  const st = stayStep();
  if (st.step === 'out') return tf('stay_next_out', { n: st.i + 1 });
  if (st.step === 'in') return t(manualFilled() ? 'stay_next_more' : 'stay_next_in');
  return t('stay_next_entries');
}
function renderStayHint() { const el = document.querySelector('#stManual .st-next'); if (el) el.textContent = stayHintText(); }
function renderManual() {
  const el = $('#stManual');
  if (!el) return;
  if (!ST.panel) { renderStayChip(); renderStayBand(); return; }
  if (ST.kind !== 'video') { el.innerHTML = S.cur && ST.kind ? `<div class="st-line"><b>${esc(t('stay_measure'))}</b> <span class="info">${esc(t('stay_only_video'))}</span></div>` : ''; renderStayChip(); renderStayBand(); return; }
  manualNormEntries();
  const rows = ST.rows, sp = staySpecies(), multi = sp.length >= 2, hit = ST.hit || {};
  const done = rows.filter(r => r.start != null && r.end != null && r.end > r.start);
  const tot = done.reduce((a, r) => a + (r.end - r.start), 0);
  const cell = (i, f, v) => `<td><input type="number" min="0" step="0.01" data-i="${i}" data-f="${f}" value="${v == null ? '' : v}" class="${hit.i === i && hit.f === f ? 'hit' : ''}" title="${esc(t('stay_cell_tip'))}"></td>`;
  const spCell = (i, r) => multi ? `<td><select data-i="${i}" data-f="sp">${sp.map(c => `<option value="${esc(c)}" ${manualRowKey(r) === c ? 'selected' : ''}>${esc(spLabel(c))}</option>`).join('')}</select></td>` : '';
  const censCell = (i, r) => `<td><select data-i="${i}" data-f="cens" class="${r.cens ? 'on' : ''}${hit.i === i && hit.f === 'cens' ? ' hit' : ''}" title="${esc(t('stay_cens_tip'))}"><option value="0" ${r.cens ? '' : 'selected'}>0</option><option value="1" ${r.cens ? 'selected' : ''}>1</option></select></td>`;
  const entInput = k => `<input type="number" min="0" step="1" data-ent="${esc(k)}" value="${ST.entries[k] == null ? '' : ST.entries[k]}" class="st-ent${hit.ent === k ? ' hit' : ''}">`;
  const entHtml = multi ? manualEntryKeys().map(k => `<label class="st-entsp">${esc(spLabel(k))} ${entInput(k)}</label>`).join('') : entInput('');
  el.innerHTML = `<div class="st-line st-mhead"><b>${esc(t('stay_measure'))}</b>${stayInMode() ? `<span class="st-badge">${esc(t('stay_mode_on'))}</span>` : ''}<span class="info">${esc(t('stay_keys_short'))}</span></div>
    <table class="st-tbl"><thead><tr><th title="${esc(t('stay_th_pass_tip'))}">${esc(t('stay_th_pass'))}</th>${multi ? `<th>${esc(t('stay_th_species'))}</th>` : ''}<th>${esc(t('stay_th_start'))}</th><th>${esc(t('stay_th_end'))}</th><th title="${esc(t('stay_cens_tip'))}">${esc(t('stay_th_cens'))}</th><th>${esc(t('stay_th_len'))}</th><th></th></tr></thead><tbody>
    ${rows.map((r, i) => `<tr data-i="${i}"><td>${i + 1}</td>${spCell(i, r)}${cell(i, 'start', r.start)}${cell(i, 'end', r.end)}${censCell(i, r)}<td class="${r.start != null && r.end != null && r.end < r.start ? 'ng' : ''}">${r.start != null && r.end != null ? (r.end - r.start).toFixed(2) : ''}</td><td><button class="small" data-del="${i}" title="${esc(t('stay_del_tip'))}">×</button></td></tr>`).join('')}
    </tbody></table>
    <div class="st-foot"><span>${esc(t('stay_total'))} <b>${tot.toFixed(1)} ${esc(t('stay_sec'))}</b>${done.length > 1 ? esc(paren(tf('stay_union', { x: manualUnion(rows).toFixed(1) }))) : ''}</span><button id="mnAdd" class="small" title="${esc(t('stay_add_tip'))}">${esc(t('stay_add'))}</button></div>
    <div class="st-entries" title="${esc(t('stay_entries_tip'))}"><b>${esc(t('stay_entries'))}</b> ${entHtml} <span class="info">${esc(t('stay_entries_help'))}</span></div>
    <div class="st-btns"><button id="mnNone" class="small" title="${esc(t('stay_none_tip'))}">${esc(t('stay_none_btn'))} <kbd>Shift+Enter</kbd></button><button id="mnClear" class="small danger-outline" title="${esc(t('stay_clear_tip'))}">${esc(t('stay_clear'))}</button><span id="mnStatus" class="info st-status">${esc(manualStatusText())}</span></div>
    <div class="info st-next">${esc(stayHintText())}</div>`;
  // 侵入・退出の欄。数値を打って Enter（か、欄を出る）: その値にする。クリックしただけで Enter: いまの再生位置を、その欄に入れ直す。
  // どちらも、その欄に色を付ける。Space は、欄の中でも再生・停止（クリックしたあと、キーで動画を動かせるように）。Shift+Enter は、侵入なしで次の動画へ
  el.querySelectorAll('table.st-tbl input[type=number]').forEach(inp => {
    const i = +inp.dataset.i, f = inp.dataset.f;
    inp.onfocus = () => { inp.dataset.v0 = inp.value; };
    inp.onchange = () => {
      const r = ST.rows[i];
      if (!r) return;
      const v = inp.value === '' ? null : parseFloat(inp.value);
      r[f] = (v == null || isNaN(v)) ? null : Math.round(Math.max(0, v) * 100) / 100;
      ST.hit = r[f] == null ? null : { i, f };
      manualAutoEntries();
      manualChanged();
    };
    inp.onkeydown = e => {
      e.stopPropagation();
      if (e.ctrlKey || e.metaKey || e.altKey) return;
      if (e.key === ' ') { e.preventDefault(); togglePlay(); return; }
      if (e.key === 'Escape') { e.preventDefault(); inp.blur(); return; }
      if (e.key !== 'Enter') return;
      e.preventDefault();
      if (e.repeat) return;
      if (e.shiftKey) { inp.blur(); if (stayHolds()) manualNoEntry(); return; }
      if (inp.value !== (inp.dataset.v0 == null ? inp.value : inp.dataset.v0) || !stayHasVideo()) { inp.blur(); return; }      // 数値を打ち直した: その値にする（onchange）
      inp.onchange = null; inp.blur();
      manualStampCell(i, f);
    };
  });
  const entCommit = inp => {      // 侵入回数の欄の値を取り込む。変わっていれば true
    const k = inp.dataset.ent, v = inp.value === '' ? null : Math.max(0, Math.round(parseFloat(inp.value)));
    const now = (v == null || isNaN(v)) ? null : v, was = ST.entries[k] == null ? null : ST.entries[k];
    if (now === was) return false;
    if (now == null) { delete ST.entries[k]; delete ST.entTouched[k]; manualAutoEntries(); if (ST.entries[k] != null) inp.value = ST.entries[k]; }      // 空に戻したら、また通過の数に合わせる
    else { ST.entries[k] = now; ST.entTouched[k] = true; }
    return true;
  };
  el.querySelectorAll('input.st-ent').forEach(inp => {
    inp.onchange = () => { if (entCommit(inp)) manualTouch(); };      // 表は作り直さない（欄が入れ替わるとフォーカスが外れて、↑ ↓ や欄の矢印のボタンを続けて押せない）
    inp.onblur = () => setTimeout(renderStayHint, 0);
    // 侵入回数の欄のキー: ↑ ↓ = 1 つ上げる・下げる。Enter = 値を取り込んで、次の動画へ（2 種以上のときは、次の種の欄へ移ってから）。Shift+Enter = 侵入なしで次の動画へ
    inp.onkeydown = e => {
      e.stopPropagation();
      if (e.ctrlKey || e.metaKey || e.altKey) return;
      if (e.key === 'ArrowUp' || e.key === 'ArrowDown') { e.preventDefault(); stayStepEntries(inp.dataset.ent, e.key === 'ArrowUp' ? 1 : -1); return; }      // 押すたびに 1 つ上がる・下がる
      if (e.key === 'Escape') { e.preventDefault(); inp.blur(); return; }
      if (e.key !== 'Enter') return;
      e.preventDefault();
      if (e.repeat) return;
      if (e.shiftKey) { inp.onchange = null; inp.blur(); manualNoEntry(); return; }
      const changed = entCommit(inp), all = [...el.querySelectorAll('input.st-ent')], at = all.indexOf(inp);
      inp.onchange = null;                             // このあと欄を出るときに、同じ値をもう一度取り込まない
      if (changed) { ST.dirty = true; clearTimeout(ST.timer); ST.timer = null; }
      if (at >= 0 && at < all.length - 1) { stayFocusEntries(all[at + 1].dataset.ent); return; }
      inp.blur();
      if (stayHolds()) stayGoNext(); else { manualFlush(); renderManual(); }
    };
  });
  el.querySelectorAll('select[data-f=sp]').forEach(sel => { sel.onchange = () => { const r = ST.rows[+sel.dataset.i]; if (r) { r.sp = sel.value; sel.blur(); manualAutoEntries(); manualChanged(); } }; });
  // 打ち切りの欄。↑ = 1、↓ = 0（0・1 のキーでも）。Enter = 確定して次の段へ。Space は、再生・停止。プルダウンで選んでもよい
  el.querySelectorAll('select[data-f=cens]').forEach(sel => {
    const i = +sel.dataset.i;
    sel.onchange = () => staySetCens(i, sel.value === '1');
    sel.onkeydown = e => {
      if (e.ctrlKey || e.metaKey || e.altKey) return;
      const k = e.key;
      if (k === 'ArrowUp' || k === 'ArrowDown' || k === '0' || k === '1') { e.preventDefault(); e.stopPropagation(); staySetCens(i, k === 'ArrowUp' || k === '1'); return; }
      if (k === ' ') { e.preventDefault(); e.stopPropagation(); togglePlay(); return; }
      if (k === 'Escape') { e.preventDefault(); e.stopPropagation(); sel.blur(); return; }
      if (k !== 'Enter') return;
      e.preventDefault(); e.stopPropagation();
      if (e.repeat) return;
      if (e.shiftKey) { sel.blur(); if (stayHolds()) manualNoEntry(); return; }
      if (stayHolds() && stayInMode()) { ST.hit = { i, f: 'cens' }; stayEnter(); } else sel.blur();      // 確定: 次の段へ（侵入回数の欄。足した行が残っていれば、欄を出るだけ）
    };
    sel.onblur = () => setTimeout(renderStayHint, 0);
  });
  el.querySelectorAll('button[data-del]').forEach(b => { b.onclick = () => { ST.rows.splice(+b.dataset.del, 1); if (!ST.rows.length) ST.rows.push(manualBlank()); ST.hit = null; manualAutoEntries(); manualChanged(); }; });
  el.querySelector('#mnAdd').onclick = () => { ST.rows.push(manualBlank()); renderManual(); };
  el.querySelector('#mnNone').onclick = manualNoEntry;
  el.querySelector('#mnClear').onclick = manualClear;
  renderStayChip(); renderStayBand(); stayConfirmLabel();
}
/* 動画の左上の札: いま記録したもの（3 秒）と、侵入だけ記録した通過があるあいだの「Enter で退出」。何もなければ出さない（動画を隠さない） */
function renderStayChip() {
  const el = $('#stayChip'); if (!el) return;
  const ok = ST.panel && ST.kind === 'video' && S.cur && ST.id === S.cur.id && !AE.on;
  const inside = ok ? ST.rows.findIndex(r => r.start != null && r.end == null) : -1;
  const show = ok && (ST.flash || inside >= 0);
  el.classList.toggle('hidden', !show);
  if (!show) return;
  el.innerHTML = (ST.flash ? `<span class="rec">${esc(ST.flash)}</span>` : '') + (inside >= 0 ? `<span>${esc(tf('stay_chip_inside', { t: ST.rows[inside].start.toFixed(2) }))}</span>` : '');
}
/* 進み具合の棒の下の細い帯: 記録した通過の区間（青。打ち切りは終わりが橙）。侵入だけの通過は細い印 */
function renderStayBand() {
  const cv = $('#stayBand'); if (!cv) return;
  const v = player();
  const dur = (S.cur && ST.id === S.cur.id && ST.kind === 'video') ? (v.duration || P.duration || 0) : 0;
  const rows = ST.panel ? ST.rows.filter(r => r.start != null || r.end != null) : [];
  const W = cv.clientWidth, H = cv.clientHeight || 4;
  if (cv.width !== W || cv.height !== H) { cv.width = W; cv.height = H; }
  const ctx = cv.getContext('2d');
  ctx.clearRect(0, 0, W, H);
  if (!dur || !rows.length || W < 20) return;
  const R = 8, x = s => R + (W - 2 * R) * Math.max(0, Math.min(1, s / dur));      // つまみの幅の半分だけ内側（つまみの中心と合うように）
  for (const r of rows) {
    if (r.start != null && r.end != null && r.end > r.start) {
      const a = x(r.start), b = x(r.end);
      ctx.fillStyle = '#2f6fed'; ctx.fillRect(a, 0, Math.max(2, b - a), H);
      if (r.cens) { ctx.fillStyle = '#e8590c'; ctx.fillRect(Math.max(a, b - 3), 0, 3, H); }
    } else { const a = x(r.start != null ? r.start : r.end); ctx.fillStyle = '#2f6fed'; ctx.fillRect(a - 1, 0, 2, H); }
  }
}

function wireStay() {
  const cv = $('#overlay');
  cv.addEventListener('mousedown', areaDown);
  window.addEventListener('mousemove', areaMove);
  window.addEventListener('mouseup', areaUp);
  cv.addEventListener('click', areaClick);
  cv.addEventListener('dblclick', areaDbl);
  cv.addEventListener('contextmenu', areaCtx);
  cv.addEventListener('mouseleave', () => { if (AE.on && (AE.hover >= 0 || AE.mouse)) { AE.hover = -1; AE.mouse = null; drawBoxes(); } });
  document.addEventListener('keydown', areaKey, true);
  $('#btnStay').onclick = () => { if (S.project) setStayPanel(!ST.panel); };
  $('#aeRedraw').onclick = areaRedraw; $('#aeUndo').onclick = areaUndo; $('#aeRedo').onclick = areaRedo;
  $('#aeDel').onclick = () => areaDeleteVertex();
  $('#aeDone').onclick = () => { if (AE.drawing && AE.pts.length >= 3) areaClose(); else areaEditEnd(); };
  // ボタンを押したあとにフォーカスを残さない（残っていると、Enter や Space がそのボタンをもう一度押してしまう）
  ['#stayBox', '#areaTools'].forEach(sel => $(sel).addEventListener('click', e => { const b = e.target.closest('button'); if (b) b.blur(); }));
  for (const el of [$('#player'), P.avi].filter(Boolean)) {
    ['durationchange', 'loadedmetadata'].forEach(ev => el.addEventListener(ev, () => { renderStayBand(); if (ST.panel && ST.area && !ST.area.own && !AE.on) renderStayArea(); }));      // 縦横の比の注意を出し直す
    el.addEventListener('play', () => { if (AE.on && !AE.drawing) areaEditEnd(); });      // 再生を始めたら、有効範囲を直すのは終わり（もう保存してある）。描いている途中は、そのまま
  }
  ['input', 'change'].forEach(ev => $('#judgePanel').addEventListener(ev, e => { if (!e.target.closest('#stayBox')) setTimeout(() => { stayConfirmLabel(); if (ST.panel && ST.kind === 'video') renderStayHint(); }, 0); }));      // 項目を変えたら（未保存になる）、ボタンを「確定」に戻す
  window.addEventListener('resize', renderStayBand);
  // 画面の割り方を変えたとき（左右の欄の境界のドラッグなど）: 動画の大きさが変わるので、重ね描きと帯を描き直す
  if (typeof ResizeObserver === 'function') new ResizeObserver(() => { if (ST.panel || AE.on) { drawBoxes(); renderStayBand(); } }).observe($('#viewWrap'));
  window.addEventListener('beforeunload', () => { if (ST.dirty && ST.id) { try { navigator.sendBeacon(`/api/items/${ST.id}/stay`, new Blob([JSON.stringify(manualBody())], { type: 'application/json' })); } catch (e) { /* 送れなくても閉じる */ } } });
  staySync();
}
