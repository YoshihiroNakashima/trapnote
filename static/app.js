'use strict';
/* TrapNote の画面（本体）: API、状態、一覧（サーバー側ページングの仮想リスト）、対象を開く、設定。再生は player.js、判定パネルは judge.js、窓は dialogs.js */

const $ = (sel) => document.querySelector(sel);
const PAGE = 200;

async function api(path, body, method) {
  const opt = { method: method || (body === undefined ? 'GET' : 'POST'), headers: {}, cache: 'no-store' };
  if (body !== undefined) { opt.headers['Content-Type'] = 'application/json'; opt.body = JSON.stringify(body); }
  const r = await fetch(path, opt);
  let data = null;
  try { data = await r.json(); } catch (e) { data = null; }
  if (!r.ok) { const err = new Error((data && data.error) || `${r.status} ${r.statusText}`); err.status = r.status; err.data = data; throw err; }
  if (data && data.error) throw new Error(data.error);
  return data;
}
function qs(obj) { return Object.entries(obj).filter(([k, v]) => v !== undefined && v !== null && v !== '' && v !== 'all').map(([k, v]) => `${encodeURIComponent(k)}=${encodeURIComponent(v)}`).join('&'); }

const S = {
  snap: null, settings: {}, project: null, facets: null, species: { species: [], fixed: [] }, fields: { fields: [] },
  filter: { station: '', season: '', status: '', species: '', species_src: '', assignee: '', text: '', folder_prefix: '', favorite: '', det: '', flag: '', agree: '', exclude: '', boxes: '', ext: '', stay: '' }, sort: 'station', desc: false,
  // 一覧の複数選択: picked = 選んだ対象の id、selAnchor = 範囲の起点（並びの位置。Ctrl+クリックした行。なければ、いま開いている行）、selFocus = 範囲のもう一方の端（Shift+↑↓ で動かす）、
  // selBase = 起点を決めたときに選んであった id（Ctrl+Shift+クリックは、これに範囲を足す）、selSeq = 選択の操作の通し番号（遅れて届いた id の並びで、新しい操作を上書きしない）、
  // idCache = いまの一覧の id の並び（一覧を読み直すまで覚えておく。Shift+クリックのたびにサーバーへ聞かない）
  picked: new Set(), selAnchor: -1, selFocus: -1, selBase: null, selSeq: 0, idCache: { token: -1, promise: null, ids: null },
  treeOpen: {},
  total: 0, pages: new Map(), pageLoading: new Map(), listToken: 0,
  cur: null, curIndex: -1, detail: null, busy: false, overlayTimer: null, playToken: 0,
  sel: [], spFields: {}, itemFields: {}, dirty: false,
  jobsTimer: null, transcoding: new Set(),
  edition: '',   // 版: public（公開版）/ lite / research（研究用）。サーバーの起動のしかたで決まる（setSnapshot で入る）
};
// 版ごとに出す機能（確認事項 125 回目）。画面の要素は class（only-research / not-lite）と style.css で隠し、処理の分かれ目はこの 2 つで見る
const isLite = () => S.edition === 'lite';
const isResearch = () => S.edition === 'research';
// 「保存用の変換」の入口（上のボタンと、「裏の処理」の窓の欄）は、いったん外した（確認事項 152 回目）。戻すときは true にする。
// index.html のボタン、窓（archiveDialog）、サーバーの処理（/api/archive/*、ArchiveJob）は残してある
const SHOW_ARCHIVE = false;

// ---------- 小道具 ----------
function esc(s) { return String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c])); }
function fmtSec(s) { if (s == null || isNaN(s)) return '–'; return s.toFixed(2); }
function fmtDur(s) { if (s == null) return ''; const m = Math.floor(s / 60), r = s - m * 60; return m ? `${m}:${r.toFixed(1).padStart(4, '0')}` : `${r.toFixed(1)} s`; }
function spByCode(code) { return S.spMap ? S.spMap[code] : null; }
function spOrderKey(code) {   // 種リストの順（固定項目は後、要確認 (low) は最後）。表の行と列をそろえるため
  if (code === '(low)') return 1e9;
  const all = (S.species.species || []).concat(S.species.fixed || []);
  const i = all.findIndex(s => s.code === code);
  return i < 0 ? 1e8 : i;
}
function sortCodes(codes) { return [...codes].sort((a, b) => spOrderKey(a) - spOrderKey(b) || String(a).localeCompare(String(b))); }
function rebuildSpMap() { S.spMap = {}; (S.species.species || []).forEach(s => { S.spMap[s.code] = s; }); (S.species.fixed || []).forEach(s => { S.spMap[s.code] = s; }); }
function spLabel(code) { const s = spByCode(code); return s ? spName(s) : code; }

let toastTimer = null;
function toast(msg, kind) {
  const el = $('#toast');
  el.textContent = msg; el.className = kind === 'error' ? 'error' : '';
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.add('hidden'), kind === 'error' ? 6000 : 2500);
}
function showModal(html) {
  $('#modalBody').innerHTML = html;
  $('#modalBack').classList.remove('hidden'); $('#modal').classList.remove('hidden');
  const first = $('#modal').querySelector('input:not([type=checkbox]), select, textarea, button');
  if (first) first.focus();
  return $('#modalBody');
}
function closeModal() { $('#modalBack').classList.add('hidden'); $('#modal').classList.add('hidden'); $('#modalBody').innerHTML = ''; }
function modalOpen() { return !$('#modal').classList.contains('hidden'); }
function confirmModal(title, body, okLabel, danger) {
  return new Promise(resolve => {
    const m = showModal(`<h3>${esc(title)}</h3><div>${body}</div>
      <div class="modal-actions"><button id="mCancel">${esc(t('cancel'))}</button><button id="mOk" class="${danger ? 'danger-outline' : 'primary'}">${esc(okLabel || t('ok'))}</button></div>`);
    m.querySelector('#mOk').onclick = () => { closeModal(); resolve(true); };
    m.querySelector('#mCancel').onclick = () => { closeModal(); resolve(false); };
    m.querySelector('#mOk').focus();
  });
}
function showOverlay(msg, sub) {
  clearTimeout(S.overlayTimer); S.overlayTimer = null;
  const o = $('#viewOverlay');
  o.innerHTML = `<div>${esc(msg)}</div>${sub ? `<div class="sub">${esc(sub)}</div>` : ''}`; o.classList.remove('hidden');
}
function showOverlayLater(msg, sub, delayMs) { clearTimeout(S.overlayTimer); S.overlayTimer = setTimeout(() => { S.overlayTimer = null; showOverlay(msg, sub); }, delayMs ?? 400); }
function hideOverlay() { clearTimeout(S.overlayTimer); S.overlayTimer = null; $('#viewOverlay').classList.add('hidden'); }

// ---------- 状態 ----------
function setSnapshot(snap) {
  S.snap = snap; S.settings = snap.settings || {}; S.project = snap.project; S.facets = snap.facets || null;
  S.edition = snap.edition || 'research';     // 版を返さないサーバー（版の切り替えより前のもの）は、全部の機能が出ていたので研究用として扱う
  S.stationAsk = !!snap.station_ask;          // 作ったばかりのプロジェクトで、まだ地点のフォルダを訊いていない（station.js）
  document.body.dataset.edition = S.edition;
  if (isLite() && S.filter.species_src) S.filter.species_src = '';      // Lite には AI の種がない
  if (snap.species) S.species = snap.species;
  if (snap.fields) S.fields = snap.fields;
  S.exportTag = snap.export_tag || '';        // 書き出すファイルの名前の前に付ける「<調査回>_」（プロジェクトを開いていなければ空）
  rebuildSpMap();
  LANG = S.settings.language || LANG;
  applyLang();
  if (typeof syncPlayerControls === 'function') syncPlayerControls();      // 再生バーの選択（開いたとき・枠の表示など）を読み直した設定に合わせる
  if (typeof staySync === 'function') staySync();                          // 右の欄の「有効範囲と滞在時間」を出すかどうか（設定 stay_panel。stay.js）
  const edName = t('ed_name_' + S.edition);
  document.title = edName;
  $('#verInfo').innerHTML = (S.edition === 'public' ? '' : `<span class="ed-chip" title="${esc(t('ed_tip_' + S.edition))}">${esc(t('ed_chip_' + S.edition))}</span>`) + esc('v' + snap.version + (snap.build_time ? ' (' + String(snap.build_time).slice(5, 16).replace('T', ' ') + ')' : ''));
  $('#verInfo').title = edName + (snap.build_time ? ' · build ' + snap.build_time : '');
  renderTarget(); renderFilters(); renderJobs(snap.jobs);
  if (typeof renderSpeciesPanel === 'function') renderSpeciesPanel();
}
async function refreshState() { setSnapshot(await api('/api/state')); }
async function refreshFacets() { if (!S.project) return; S.facets = await api('/api/project/facets'); renderFilters(); renderTarget(); renderCounts(); spotRefresh(); stnMaybeAsk(); }
async function refreshCurrent() {   // 開いている対象の判定・検出だけ読み直す（再生はそのまま）
  if (!S.cur || S.busy) return;
  const id = S.cur.id;
  try {
    const d = await api(`/api/items/${id}`);
    if (!S.cur || S.cur.id !== id) return;
    const playing = S.cur.det_state === d.det_state && S.cur.status === d.status && S.cur.updated_at === d.updated_at;
    if (playing) return;
    S.cur = d; S.detail = d;
    renderItemHead(d); loadJudgement(d); loadBoxes(d); loadCrops(d);
  } catch (e) { /* */ }
}

function renderTarget() {
  const el = $('#targetLabel');
  if (!S.project || !S.project.root) { el.textContent = t('no_project'); return; }
  const f = S.facets || {};
  const c = f.counts || {};
  const cross = S.project.kind === 'cross';
  const parts = [`${esc(S.project.name)}${cross ? ` <span class="chip human" title="${esc(t('cross_chip_tip'))}">${esc(t('cross_chip'))}</span>` : ''}`,
    cross ? `${t('cross_sources_n')} ${(S.project.sources || []).length}` : `${esc(S.project.root)}`, `${f.total ?? 0} ${t('items')}`, `${t('verified')} ${c.verified || 0} / ${f.total ?? 0}`];
  if (f.missing) parts.push(`<span style="color:#c0392b">${t('missing')} ${f.missing}</span>`);
  if (f.meta_pending) parts.push(`${t('meta_pending')} ${f.meta_pending}`);
  if (f.corrected) parts.push(`⏱ ${f.corrected}`);
  if (S.snap && S.snap.conflicts_n) parts.push(`<span style="color:#c0392b">${t('conflicts_badge')} ${S.snap.conflicts_n}</span>`);
  const ef = S.project.exported_from;
  if (!cross && ef && ef.dir) parts.push(`<span class="clickable" id="btnOrigin" title="${esc(t('origin_tip'))}">${esc(t('origin_open'))}: ${esc(ef.project || ef.dir)}</span>`);     // 写した元（横断プロジェクトなど）へ戻る
  if (S.project.legacy_named) parts.push(`<span class="clickable" id="btnTidy" style="color:#8a5a00" title="${esc(t('op_tidy_tip'))}">${esc(t('op_legacy'))} → ${esc(t('op_tidy'))}</span>`);   // 旧形式（動画は親フォルダ）: 自己完結のフォルダに整える
  el.innerHTML = parts.join(' · ');
  const bo = el.querySelector('#btnOrigin');
  if (bo) bo.onclick = () => openProjectPath(ef.dir);
  const bt = el.querySelector('#btnTidy');
  if (bt) bt.onclick = () => tidyProject(S.project.dir, false);
  // 横断プロジェクトでは「参照先と取り込み」を出し、参照先の動画を書き換える機能（保存用の変換）と走査前提の読み込みは隠す
  $('#btnCross').classList.toggle('hidden', !cross);
  ['#btnTimelapse', '#btnImport'].forEach(sel => $(sel).classList.toggle('hidden', cross));
  $('#btnArchive').classList.toggle('hidden', cross || !SHOW_ARCHIVE);
  if (typeof layoutChanged === 'function') layoutChanged();       // 出すボタンが変わったら、上のバーを合わせ直す（layout.js）
}

// ---------- 絞り込み ----------
function fillSelect(sel, opts, value) {
  sel.innerHTML = opts.map(([v, l]) => `<option value="${esc(v)}">${esc(l)}</option>`).join('');
  sel.value = value; if (sel.value !== value) sel.value = opts.length ? opts[0][0] : '';
}
/* フォルダの木で選んだ所と、絞り込みの「地点」の欄をそろえる（確認事項 185 回目）。
   木で地点のフォルダを選ぶと、一覧はその地点だけになるのに、「地点」の欄は「すべての地点」のままで、どちらが効いているのか分からなかった。
   木で選んだフォルダの中が 1 地点だけなら、欄にもその地点を出す（条件は木が持つ。S.filter.station は空のまま）。
   欄で「すべての地点」や、木の外の地点を選んだら、木の選択を、その地点が入る所まで上げる */
function stationsUnder(prefix) {
  const out = new Set();
  ((S.facets && S.facets.folder_stations) || []).forEach(([folder, st]) => { if (!prefix || folder === prefix || String(folder).startsWith(prefix + '/')) out.add(st); });
  return out;
}
function treeStation() {      // 木で選んだフォルダの中が 1 地点だけなら、その地点。そうでなければ ''
  const p = S.filter.folder_prefix || '';
  if (!p) return '';
  const u = stationsUnder(p);
  return u.size === 1 ? [...u][0] : '';
}
function stationChosen(v) {   // 「地点」の欄で v を選んだ
  let p = S.filter.folder_prefix || '';
  const up = q => (q.includes('/') ? q.slice(0, q.lastIndexOf('/')) : '');
  if (p && !v) { while (p && stationsUnder(p).size <= 1) p = up(p); }      // すべての地点: 地点が 2 つ以上入る所まで上がる（なければ、いちばん上）
  else if (p && v) { while (p && !stationsUnder(p).has(v)) p = up(p); }     // 木の外の地点: その地点が入る所まで上がる
  S.filter.folder_prefix = p;
  S.filter.station = (v && v === treeStation()) ? '' : v;                   // 木が同じ地点を指していれば、条件は木に任せる
}
function renderFilters() {
  const f = S.facets || { stations: [], seasons: [], assignees: [], species_counts: {} };
  fillSelect($('#fStation'), [['', t('all_stations')]].concat((f.stations || []).map(s => [s, s])), S.filter.station || treeStation());
  fillSelect($('#fSeason'), [['', t('all_seasons')]].concat((f.seasons || []).map(s => [s, s])), S.filter.season);
  $('#fSeason').classList.toggle('hidden', !(f.seasons || []).length);
  const bt = (f.batches || []).filter(Boolean);
  fillSelect($('#fBatch'), [['', t('all_batches')]].concat(bt.map(b => [b, b])), S.filter.batch);
  $('#fBatch').classList.toggle('hidden', !bt.length);
  fillSelect($('#fStatus'), [['', t('all_status')], ['new', t('st_new')], ['auto', t('st_auto')], ['verified', t('st_verified')], ['unverified', t('st_unverified')]], S.filter.status);
  renderSpeciesFilter(f.species_counts || {});
  renderExtFilter();
  const asg = f.assignees || [];
  $('#fAssignee').classList.toggle('hidden', !asg.length);
  fillSelect($('#fAssignee'), [['', t('all_assignees')]].concat(asg.map(a => [a, a])), S.filter.assignee);
  renderTree();
  $('#fFav').checked = !!S.filter.favorite;
  const low = f.low || 0, ag = f.agree || {};
  const cnt = n => n ? ` (${n})` : '';
  // Lite には種の AI と再学習がないので、それに関わる条件（要確認、AI との比較、学習から外した、学習枠）と並べ方（確信度、学習枠）は出さない
  const aiOnly = new Set(['cmp:disagree', 'cmp:partial', 'cmp:agree', 'cmp:nohuman', 'cmp:any', 'cmp:rechecked', 'excl', 'crops', 'train', 'confidence']);
  const forEd = opts => isLite() ? opts.filter(o => !aiOnly.has(o[0])) : opts;
  // 滞在時間の手動計測と有効範囲の枠（stay.js）: 右の欄に出しているか、もう記録があるか、その条件で絞り込んでいるときだけ、品書きに出す
  const sy = f.stay || {};
  const stayOn = (typeof stayPanelOn === 'function' && stayPanelOn()) || (sy.done || 0) + (sy.none || 0) + (sy.areas || 0) > 0 || !!S.filter.stay;
  const stayOpts = stayOn ? ['todo', 'done', 'none', 'area', 'noarea'].map(k => ['stay:' + k, t('f_stay_' + k)]) : [];
  fillSelect($('#fDet'), forEd([['', t('all_det')], ['low', `${t('det_low')}${cnt(low)}`],
      ['cmp:disagree', `${t('cmp_disagree')}${cnt(ag.mismatch)}`], ['cmp:partial', `${t('cmp_partial')}${cnt(ag.partial)}`], ['cmp:agree', `${t('cmp_agree')}${cnt(ag.match)}`], ['cmp:nohuman', t('cmp_nohuman')], ['cmp:any', `${t('cmp_any')}${cnt(ag.auto)}`], ['cmp:rechecked', `${t('cmp_rechecked')}${cnt(ag.rechecked)}`], ['excl', `${t('det_excluded')}${cnt(f.excluded)}`],
      ['box:0', t('det_box0')], ['box:1', t('det_box1')], ['box:2', t('det_box2')], ['box:3+', t('det_box3')],
      ['crops', t('det_crops')], ['train', t('det_train')],
      ['todo', t('det_todo')], ['done', t('det_done')], ['animal', t('det_animal')], ['person', t('det_person')], ['vehicle', t('det_vehicle')], ['none', t('det_none')], ['failed', t('det_failed')]]).concat(stayOpts),
    S.filter.stay ? 'stay:' + S.filter.stay : S.filter.flag === 'low' ? 'low' : S.filter.exclude ? 'excl' : S.filter.boxes ? 'box:' + S.filter.boxes : (S.filter.agree ? 'cmp:' + S.filter.agree : (S.filter.det || '')));
  fillSelect($('#sortSel'), forEd([['station', t('sort_station')], ['datetime', t('sort_datetime')], ['name', t('sort_name')], ['path', t('sort_path')], ['status', t('sort_status')], ['updated', t('sort_updated')], ['confidence', t('sort_confidence')], ['boxes', t('sort_boxes')], ['crops', t('sort_crops')], ['id', t('sort_id')]]), S.sort);
  $('#sortDir').textContent = S.desc ? '↑' : '↓';
}
// ---------- フォルダの木（Picasa 風。クリックでその中に絞り込む） ----------
function buildTree(folders) {
  const root = { name: '', path: '', n: 0, verified: 0, favorite: 0, children: new Map() };
  (folders || []).forEach(f => {
    const parts = (f.folder || '').split('/').filter(Boolean);
    let node = root;
    root.n += f.n; root.verified += f.verified || 0; root.favorite += f.favorite || 0;
    let path = '';
    parts.forEach(pn => {
      path = path ? path + '/' + pn : pn;
      if (!node.children.has(pn)) node.children.set(pn, { name: pn, path, n: 0, verified: 0, favorite: 0, children: new Map() });
      node = node.children.get(pn);
      node.n += f.n; node.verified += f.verified || 0; node.favorite += f.favorite || 0;
    });
    if (!parts.length) root.own = (root.own || 0) + f.n;
  });
  return root;
}
function renderTree() {
  const el = $('#folderTree');
  const f = S.facets;
  if (!f || !f.folders || !f.folders.length) { el.innerHTML = ''; return; }
  const root = buildTree(f.folders);
  // 前に開いていたプロジェクトのフォルダが残っていて 0 件、にならないように、木にないフォルダの選択は外す
  const known = new Set((S.facets && S.facets.folders || []).map(f => f.folder || f.path || ''));
  if (S.filter.folder_prefix && S.facets && ![...known].some(k => k === S.filter.folder_prefix || k.startsWith(S.filter.folder_prefix + '/'))) { S.filter.folder_prefix = ''; saveUi(); }
  const sel = S.filter.folder_prefix || '';
  const rows = [];
  const line = (node, depth, isRoot) => {
    const kids = [...node.children.values()].sort((a, b) => a.name.localeCompare(b.name, undefined, { numeric: true }));
    const open = isRoot || S.treeOpen[node.path] !== false && (S.treeOpen[node.path] === true || depth < 2 || sel.startsWith(node.path + '/') || sel === node.path);
    const tog = kids.length ? (open ? '▾' : '▸') : '';
    rows.push(`<div class="tn${(isRoot ? sel === '' : sel === node.path) ? ' sel' : ''}" data-p="${esc(node.path)}" style="padding-left:${6 + depth * 14}px" title="${esc(node.path || '/')}">
      <span class="tog" data-tog="${esc(node.path)}">${tog}</span><span class="ico">${isRoot ? '🖿' : '📁'}</span><span class="nm">${esc(isRoot ? (S.project ? S.project.name : '') : node.name)}</span>
      ${node.favorite ? `<span class="fav">★${node.favorite}</span>` : ''}<span class="cnt${node.verified === node.n && node.n ? ' done' : ''}">${node.verified}/${node.n}</span></div>`);
    if (open) kids.forEach(k => line(k, depth + 1, false));
  };
  line(root, 0, true);
  el.innerHTML = rows.join('');
  el.querySelectorAll('.tn').forEach(div => {
    div.onclick = e => {
      const tg = e.target.closest('.tog');
      if (tg && tg.textContent) { S.treeOpen[tg.dataset.tog] = tg.textContent !== '▾'; saveUi(); renderTree(); return; }
      S.filter.folder_prefix = div.dataset.p;
      // 「地点」の欄で選んであった地点が、このフォルダの中になければ外す（0 件になるので）。同じ地点なら、条件は木に任せる
      if (S.filter.station && (!stationsUnder(div.dataset.p).has(S.filter.station) || S.filter.station === treeStation())) S.filter.station = '';
      saveUi(); renderTree(); renderFilters(); reloadList();
    };
  });
}

function listQuery(extra) { return qs(Object.assign({}, S.filter, { sort: S.sort, desc: S.desc ? 1 : 0 }, extra || {})); }
function saveUi() { api('/api/ui', { filter: S.filter, sort: S.sort, desc: S.desc, treeOpen: S.treeOpen }).catch(() => {}); }

// ---------- 一覧（サーバー側ページングの仮想リスト） ----------
const VLIST = { height: 68, first: -1, last: -1, wired: false, ticking: false };
async function reloadList(keepScroll) {
  if (typeof advOnReload === 'function') advOnReload();      // 高度な検索の別窓に、いまの絞り込みを知らせる（search_main.js）
  if (!S.project || !S.project.root) { S.total = 0; S.pages.clear(); renderWindow(true); renderCounts(); return; }
  const token = ++S.listToken;
  S.pages.clear(); S.pageLoading.clear();
  clearSelection(false);
  const ul = $('#itemList');
  if (!keepScroll) ul.scrollTop = 0;
  const d = await api(`/api/items?${listQuery({ offset: 0, limit: PAGE, count: 1 })}`);
  if (token !== S.listToken) return;
  S.total = d.total; S.pages.set(0, d.rows); S.transcoding = new Set(d.transcoding || []);
  renderWindow(true); renderCounts(); renderItemPos();
}
function renderCounts() {
  const f = S.facets || {}; const c = f.counts || {};
  $('#counts').innerHTML = `${S.total} ${t('items')}　` + ['new', 'auto', 'verified'].filter(s => c[s]).map(s => `<span class="cnt st-${s}">${esc(t('st_' + s))} ${c[s]}</span>`).join(' ') +
    (f.low ? ` <span class="cnt st-low" title="${esc(t('det_low_tip'))}">${esc(t('det_low'))} ${f.low}</span>` : '') +
    (f.agree && f.agree.mismatch ? ` <span class="cnt st-mismatch clickable" id="cntMismatch" title="${esc(t('cmp_disagree_tip'))}">≠AI ${f.agree.mismatch}</span>` : '');
  const cm = $('#cntMismatch');
  if (cm) cm.onclick = () => { $('#fDet').value = 'cmp:disagree'; $('#fDet').dispatchEvent(new Event('change')); };
  // 絞り込み（フォルダ以外）が効いているときは、それと分かるようにして外せるようにする（フォルダを選んでも 0 件、を防ぐ）
  const active = activeFilterNames();
  if (active.length) $('#counts').innerHTML += ` <span class="cnt st-filter clickable" id="cntFilter" title="${esc(active.join(' · '))}">${esc(t('filter_on'))} ${active.length} ✕</span>`;
  const cf = $('#cntFilter');
  if (cf) cf.onclick = clearFilters;
  ['fStation', 'fSeason', 'fBatch', 'fStatus', 'fAssignee', 'fDet'].forEach(id => { const el = $('#' + id); if (el) el.classList.toggle('active', !!el.value); });
  $('#fSpecies').classList.toggle('active', !!S.filter.species);
  $('#fText').classList.toggle('active', !!S.filter.text);
  if (typeof renderFiltBar === 'function') renderFiltBar();       // 畳んだ帯に、付けている条件を出す（layout.js）
}
// 種の絞り込み: 印を付ける窓。何も付けなければ全部。「動物なし」「種あり」は単独。2 種以上に印を付けたら「全部含む」（2 種が同時に映った動画）か「いずれか」
// S.filter.species: '' / 'none' / 'any' / 'deer' / 'deer+boar'（全部含む）/ 'deer,boar'（いずれか）
function spFilterParse(v) {
  if (!v) return { kind: '', codes: [], mode: 'all' };
  if (v === 'none' || v === 'any' || v === 'multi') return { kind: v, codes: [], mode: 'all' };
  if (v.includes('+')) return { kind: 'codes', codes: v.split('+').filter(Boolean), mode: 'all' };
  return { kind: 'codes', codes: v.split(',').filter(Boolean), mode: 'any' };
}
function spFilterLabel(v, src) {
  const f = spFilterParse(v);
  const pre = src === 'ai' && f.kind ? `${t('sp_src_ai_short')}: ` : '';
  if (!f.kind) return t('all_species');
  if (f.kind === 'none') return pre + t('sp_none');
  if (f.kind === 'any') return pre + t('sp_any');
  if (f.kind === 'multi') return pre + t('sp_multi');
  const names = f.codes.map(spLabel);
  return pre + (f.codes.length === 1 ? names[0] : `${names.join(f.mode === 'all' ? ' + ' : ' / ')}`);
}
function renderSpeciesFilter(sc) {
  const btn = $('#fSpecies'), pop = $('#fSpeciesPop');
  const cur = spFilterParse(S.filter.species);
  const src = S.filter.species_src === 'ai' ? 'ai' : '';
  btn.textContent = spFilterLabel(S.filter.species, src) + ' ▾';
  const all = (S.species.species || []).concat(S.species.fixed || []).filter(s => s.enabled || sc[s.code] || s.fixed || cur.codes.includes(s.code));
  pop.innerHTML = `<div class="msel-mode not-lite"><span class="info">${esc(t('sp_src'))}</span><label class="chk" title="${esc(t('sp_src_human_tip'))}"><input type="radio" name="fspSrc" value="" ${src ? '' : 'checked'}> ${esc(t('sp_src_human'))}</label><label class="chk" title="${esc(t('sp_src_ai_tip'))}"><input type="radio" name="fspSrc" value="ai" ${src ? 'checked' : ''}> ${esc(t('sp_src_ai'))}</label></div>
    <div class="msel-head"><label class="chk"><input type="radio" name="fspKind" value="" ${!cur.kind ? 'checked' : ''}> ${esc(t('all_species'))}</label><label class="chk"><input type="radio" name="fspKind" value="none" ${cur.kind === 'none' ? 'checked' : ''}> ${esc(t('sp_none'))}</label><label class="chk"><input type="radio" name="fspKind" value="any" ${cur.kind === 'any' ? 'checked' : ''}> ${esc(t('sp_any'))}</label><label class="chk" title="${esc(t('sp_multi_tip'))}"><input type="radio" name="fspKind" value="multi" ${cur.kind === 'multi' ? 'checked' : ''}> ${esc(t('sp_multi'))}</label></div>
    <div class="msel-mode"><span class="info">${esc(t('sp_pick_help'))}</span><label class="chk" title="${esc(t('sp_mode_all_tip'))}"><input type="radio" name="fspMode" value="all" ${cur.mode === 'all' ? 'checked' : ''}> ${esc(t('sp_mode_all'))}</label><label class="chk" title="${esc(t('sp_mode_any_tip'))}"><input type="radio" name="fspMode" value="any" ${cur.mode === 'any' ? 'checked' : ''}> ${esc(t('sp_mode_any'))}</label></div>
    <div class="msel-mode"><button type="button" class="small" id="fspAllAnimals" title="${esc(t('sp_all_animals_tip'))}">${esc(t('sp_all_animals'))}</button><button type="button" class="small" id="fspClear">${esc(t('sp_clear_picks'))}</button></div>
    <div class="msel-grid">${all.map(s => `<label class="chk"><input type="checkbox" data-sp="${esc(s.code)}" ${cur.codes.includes(s.code) ? 'checked' : ''}> ${esc(spName(s))}${sc[s.code] ? ` <span class="info">(${sc[s.code]})</span>` : ''}</label>`).join('')}</div>`;
  const apply = () => {
    const kind = pop.querySelector('input[name="fspKind"]:checked').value;
    const codes = [...pop.querySelectorAll('input[data-sp]:checked')].map(c => c.dataset.sp);
    const mode = pop.querySelector('input[name="fspMode"]:checked').value;
    S.filter.species = codes.length ? codes.join(mode === 'all' ? '+' : ',') : kind;
    S.filter.species_src = pop.querySelector('input[name="fspSrc"]:checked').value;
    btn.textContent = spFilterLabel(S.filter.species, S.filter.species_src) + ' ▾';
    btn.classList.toggle('active', !!S.filter.species);
    saveUi(); reloadList();
  };
  pop.querySelectorAll('input[name="fspSrc"]').forEach(r => { r.onchange = apply; });
  pop.querySelectorAll('input[name="fspKind"]').forEach(r => { r.onchange = () => { pop.querySelectorAll('input[data-sp]').forEach(c => { c.checked = false; }); apply(); }; });
  pop.querySelectorAll('input[name="fspMode"]').forEach(r => { r.onchange = apply; });
  pop.querySelectorAll('input[data-sp]').forEach(c => { c.onchange = () => { pop.querySelector('input[name="fspKind"][value=""]').checked = true; apply(); }; });
  // 動物の種に一括で印（固定項目 = 動物なし・人・車・有効範囲・不明は付けない）。全部に印なら「いずれか」でないと何も残らないので「いずれか」に
  pop.querySelector('#fspAllAnimals').onclick = e => {
    e.preventDefault(); e.stopPropagation();
    const fixed = new Set((S.species.fixed || []).map(s => s.code));
    pop.querySelectorAll('input[data-sp]').forEach(c => { c.checked = !fixed.has(c.dataset.sp); });
    pop.querySelector('input[name="fspKind"][value=""]').checked = true;
    pop.querySelector('input[name="fspMode"][value="any"]').checked = true;
    apply();
  };
  pop.querySelector('#fspClear').onclick = e => { e.preventDefault(); e.stopPropagation(); pop.querySelectorAll('input[data-sp]').forEach(c => { c.checked = false; }); pop.querySelector('input[name="fspKind"][value=""]').checked = true; apply(); };
}
// ---------- 表示する拡張子（一覧に出すファイルの種類。AVI だけ、MP4 と JPG だけ、など） ----------
// S.filter.ext: ''（全部）/ 'avi,mp4'（出す拡張子。小文字）。あとからいつでも変えられる。フォルダの選択と同じ扱い: 「絞り込み中 ✕」では外れず、プロジェクトごとに覚える。
// 品書きは、開いたときにサーバーへ聞く（/api/items/exts。プロジェクトにある拡張子と数）
function extFilterList() { return String(S.filter.ext || '').split(',').map(s => s.trim().toLowerCase()).filter(Boolean); }
function extFilterText() { return extFilterList().map(e => e.toUpperCase()).join('・'); }
function renderExtFilter() {
  const btn = $('#fExt'); if (!btn) return;
  const on = extFilterList().length > 0;
  btn.textContent = (on ? extFilterText() : t('ext_all')) + ' ▾';
  btn.classList.toggle('active', on);
}
function setExtFilter(exts) {
  S.filter.ext = (exts || []).join(',');
  renderExtFilter(); saveUi();
  return reloadList().catch(e => toast(e.message, 'error'));
}
async function openExtFilter() {
  const pop = $('#fExtPop');
  pop.innerHTML = `<div class="info">${esc(t('loading'))}</div>`;
  pop.classList.remove('hidden');
  let rows;
  try { rows = (await api('/api/items/exts')).exts || []; } catch (e) { pop.innerHTML = `<div class="sp-warn">${esc(e.message)}</div>`; return; }
  const cur = extFilterList();
  cur.forEach(e => { if (!rows.some(r => r.ext === e)) rows.push({ ext: e, kind: '', n: 0 }); });      // 前に選んだが、いまは 1 本もない拡張子
  const kinds = new Set(rows.filter(r => r.n).map(r => r.kind));
  const kindName = k => (k === 'video' ? t('adv_kind_video') : k === 'image' ? t('adv_kind_image') : '');
  pop.innerHTML = `<div class="msel-head"><b>${esc(t('ext_title'))}</b></div>
    <div class="msel-mode"><button type="button" class="small" data-pick="all">${esc(t('ext_pick_all'))}</button>${kinds.size > 1 ? `<button type="button" class="small" data-pick="video">${esc(t('ext_pick_video'))}</button><button type="button" class="small" data-pick="image">${esc(t('ext_pick_image'))}</button>` : ''}</div>
    <div class="msel-grid ext-grid">${rows.map(r => `<label class="chk"><input type="checkbox" data-ext="${esc(r.ext)}" data-kind="${esc(r.kind)}" ${!cur.length || cur.includes(r.ext) ? 'checked' : ''}> <b>${esc(r.ext.toUpperCase())}</b> <span class="info">${esc(kindName(r.kind))} ${r.n}</span></label>`).join('') || `<span class="info">${esc(t('empty_none'))}</span>`}</div>
    <div class="info ext-help">${esc(t('ext_help'))}</div>`;
  if (typeof fitMsel === 'function') fitMsel(pop);
  const boxes = () => [...pop.querySelectorAll('input[data-ext]')];
  const apply = () => { const on = boxes().filter(c => c.checked).map(c => c.dataset.ext); setExtFilter(on.length === boxes().length ? [] : on); };
  boxes().forEach(c => { c.onchange = () => {
    if (!boxes().some(x => x.checked)) { c.checked = true; toast(t('ext_need_one')); return; }      // 1 つも出さない、にはしない
    apply();
  }; });
  pop.querySelectorAll('button[data-pick]').forEach(b => { b.onclick = e => {
    e.preventDefault(); e.stopPropagation();
    const k = b.dataset.pick;
    boxes().forEach(c => { c.checked = k === 'all' || c.dataset.kind === k; });
    apply();
  }; });
}
function activeFilterNames() {
  const f = S.filter, out = [];
  if (f.station) out.push(`${t('filter_station')}: ${f.station}`);
  if (f.season) out.push(`${t('filter_season')}: ${f.season}`);
  if (f.batch) out.push(`${t('filter_batch')}: ${f.batch}`);
  if (f.status) out.push(`${t('filter_status')}: ${t('st_' + f.status)}`);
  if (f.species) out.push(`${t('filter_species')}: ${spFilterLabel(f.species, f.species_src)}`);
  if (f.assignee) out.push(`${t('filter_assignee')}: ${f.assignee}`);
  if (f.text) out.push(`${t('filter_text')}: ${f.text}`);
  if (f.favorite) out.push('★');
  if (f.flag === 'low') out.push(t('det_low'));
  if (f.exclude) out.push(t('det_excluded'));
  if (f.boxes) out.push(`${t('boxes_n')} ${f.boxes}`);
  if (f.agree) out.push(t('cmp_' + f.agree) || f.agree);
  if (f.det) out.push(t('det_' + f.det) || f.det);
  if (f.stay) out.push(t('f_stay_' + f.stay) || f.stay);
  if (f.ids) out.push(t('sc_filter'));       // 抜き取りの確認: 一覧を、抜き取った動画だけにしている
  if (typeof advFilterNames === 'function') out.push(...advFilterNames(f));      // 簡易の欄にない条件（高度な検索の別窓で付けたもの。search_main.js）
  return out;
}
// 開いた直後、前回から残っていた絞り込みで 0 件なら外す（「AI と不一致」が残って 0 件のまま、を防ぐ）。動画がそもそもないときは何もしない
async function autoClearIfEmpty() {
  if (!S.project || S.total || !activeFilterNames().length) return;
  const c = (S.facets && S.facets.counts) || {};
  if (!((c.new || 0) + (c.auto || 0) + (c.verified || 0))) return;
  clearFilters();
  toast(t('filter_auto_cleared'));
}
// 横断で取り込みが終わったら、その組だけを一覧に出す
async function showBatch(batch) {
  if (typeof advReset === 'function') advReset();      // 簡易の欄にない条件（高度な検索）も外す
  if (!S.project) return;
  await refreshFacets();
  Object.assign(S.filter, { station: '', season: '', batch: batch || '', status: '', species: '', assignee: '', text: '', favorite: '', det: '', flag: '', agree: '', exclude: '', boxes: '', stay: '' });
  $('#fText').value = '';
  renderFilters(); saveUi(); await reloadList();
  toast(batch ? `${t('filter_batch')} ${batch}: ${S.total} ${t('items')}` : `${S.total} ${t('items')}`);
}
function clearFilters() {   // フォルダの選択（木）はそのまま
  if (typeof advReset === 'function') advReset();      // 簡易の欄にない条件（高度な検索）も外す
  Object.assign(S.filter, { station: '', season: '', batch: '', status: '', species: '', species_src: '', assignee: '', text: '', favorite: '', det: '', flag: '', agree: '', exclude: '', boxes: '', stay: '', ids: '' });
  $('#fText').value = '';
  renderFilters(); saveUi(); reloadList();
}
function rowAt(i) { const p = Math.floor(i / PAGE); const page = S.pages.get(p); return page ? page[i - p * PAGE] : undefined; }
async function ensurePage(p, token) {
  if (S.pages.has(p) || S.pageLoading.has(p)) return;
  const pr = api(`/api/items?${listQuery({ offset: p * PAGE, limit: PAGE })}`).then(d => {
    if (token !== S.listToken) return;
    S.pages.set(p, d.rows); S.pageLoading.delete(p); renderWindow(true);
  }).catch(e => { S.pageLoading.delete(p); console.error(e); });
  S.pageLoading.set(p, pr);
}
async function rowAtAsync(i) {
  if (i < 0 || i >= S.total) return null;
  const p = Math.floor(i / PAGE);
  if (!S.pages.has(p)) { await ensurePage(p, S.listToken); if (S.pageLoading.has(p)) await S.pageLoading.get(p); }
  return rowAt(i) || null;
}
function rowHtml(it, i) {
  if (!it) return `<li class="item" data-i="${i}"><span class="thumb"></span><span class="name">…</span></li>`;
  const sp = judgementsHtml(it);
  const tc = S.transcoding.has(it.id) ? ' <span class="tc">⟳</span>' : '';
  return `<li class="item st-${it.status}${S.cur && S.cur.id === it.id ? ' current' : ''}${S.picked.has(it.id) ? ' selected' : ''}${it.missing ? ' missing' : ''}" data-id="${it.id}" data-i="${i}" title="${esc(it.rel_path)}">
    <img class="thumb" loading="lazy" src="/api/items/${it.id}/thumb" alt="" onerror="this.style.visibility='hidden'">
    <span class="name">${it.favorite ? '<span class="star">★</span>' : ''}${it.train_exclude ? `<span class="excl" title="${esc(t('det_excluded'))}">🚫</span>` : ''}${it.kind === 'image' ? '🖼 ' : ''}${esc(it.name)}${it.missing ? (LANG === 'ja' ? ' ！' : ' !') : ''}${tc}</span>
    <span class="badge">${esc(badgeText(it))}</span>
    <span class="sub">${typeof stayRowHtml === 'function' ? stayRowHtml(it) : ''}${esc(it.station || '')}${it.station ? ' · ' : ''}${it.datetime_corrected ? `<span class="dtc" title="${esc(it.datetime || '')}">⏱ ${esc(it.datetime_corrected)}</span>` : esc(it.datetime || '')}${it.det_state === 1 ? ` · <span class="nbox" title="${esc(t('boxes_n_tip'))}">${esc(t('boxes_n'))} ${it.n_boxes || 0}</span>` : ''}${it.note ? ' · ' + esc(it.note) : ''}</span>
    <span class="jud">${sp || '<span class="info">—</span>'}</span></li>`;
}
/* 状態の札: 未確認のうち、判定が Timelapse / CSV から取り込んだものは「取り込み」、モデルのものは「AI 判定」 */
function badgeText(it) {
  if (it.status === 'auto' && (it.judgements || []).length) {
    if (it.judgements.every(j => j.origin === 'csv')) return t('st_csv');
    if (it.judgements.every(j => j.origin === 'auto')) return t('st_ai');
  }
  return t('st_' + it.status);
}
/* 一覧の行の判定: 「人 ニホンジカ · AI イノシシ ≠」。人 = 緑、AI = 青（右の欄の箱と同じ色）。人の判定と AI が一致なら AI 側は ✓ だけ */
function judgementsHtml(it) {
  const js = it.judgements || [];
  const human = js.filter(j => it.status === 'verified' || j.origin === 'csv' || j.origin === 'manual');
  const aiOwn = !human.length && js.length && js.every(j => j.origin === 'auto');
  const parts = [];
  if (human.length) parts.push(`<span class="jtag human">${esc(t('cmp_human'))}</span><span class="sp human">${esc(human.map(j => spLabel(j.species)).join(', '))}</span>`);
  const ai = it.auto || (aiOwn ? js.map(j => ({ species: j.species })) : null);
  if (ai) {
    const names = ai.length ? ai.map(a => spLabel(a.species)).join(', ') : t('det_low');
    if (human.length && it.agree === 1) parts.push(`<span class="jtag ai">AI</span><span class="sp ai">✓</span>`);
    else parts.push(`<span class="jtag ai">AI</span><span class="sp ai ${it.agree === 3 ? 'ng' : ''}">${esc(names)}${it.agree === 3 ? ' ≠' : (it.agree === 2 ? ' ≈' : '')}</span>`);
  }
  return parts.join(' · ');
}
function renderWindow(force) {
  const ul = $('#itemList'), h = VLIST.height, n = S.total;
  if (!VLIST.wired) {
    VLIST.wired = true;
    ul.addEventListener('scroll', () => { if (!VLIST.ticking) { VLIST.ticking = true; requestAnimationFrame(() => { VLIST.ticking = false; renderWindow(); }); } });
    // Shift・Ctrl を押しながら行を押したときに、ブラウザが文字を選択しない（前に押した所からここまで、ほかの欄の文字まで青くなる）ように、押した時点で止める
    ul.addEventListener('mousedown', e => { if (e.button === 0 && (e.shiftKey || e.ctrlKey || e.metaKey) && e.target.closest('li.item')) e.preventDefault(); });
    ul.addEventListener('click', e => {
      const li = e.target.closest('li.item'); if (!li || !li.dataset.id) return;
      const id = parseInt(li.dataset.id), i = parseInt(li.dataset.i);
      const mod = e.ctrlKey || e.metaKey;
      if (e.shiftKey) { e.preventDefault(); selectRange(i, mod); return; }       // 起点からここまで（Ctrl も押していれば、前の選択に足す）
      if (mod) { e.preventDefault(); toggleSelect(id, i); return; }              // 1 本ずつ足す・外す
      if (S.picked.size) clearSelection(true);
      openItem(id, i);
    });
    ul.addEventListener('contextmenu', e => {
      const li = e.target.closest('li.item'); if (!li || !li.dataset.id) return;
      e.preventDefault();
      const id = parseInt(li.dataset.id), i = parseInt(li.dataset.i);
      if (!S.picked.has(id)) { clearSelection(false); S.picked.add(id); S.selAnchor = i; S.selFocus = i; S.selBase = new Set(S.picked); selChanged(); }
      showCtxMenu(e.clientX, e.clientY, id, i);
    });
    window.addEventListener('resize', () => renderWindow(true));
  }
  const vis = Math.ceil((ul.clientHeight || 600) / h) + 1, buf = 10;
  const first = Math.max(0, Math.floor(ul.scrollTop / h) - buf), last = Math.min(n, first + vis + 2 * buf);
  if (!force && first === VLIST.first && last === VLIST.last) return;
  VLIST.first = first; VLIST.last = last;
  const token = S.listToken;
  for (let p = Math.floor(first / PAGE); p <= Math.floor(Math.max(first, last - 1) / PAGE); p++) if (p * PAGE < n) ensurePage(p, token);
  const rows = [];
  for (let i = first; i < last; i++) rows.push(rowHtml(rowAt(i), i));
  ul.innerHTML = `<li class="spacer" style="height:${first * h}px"></li>` + rows.join('') + `<li class="spacer" style="height:${Math.max(0, n - last) * h}px"></li>`;
  if (!n && S.project) {                    // 0 件のときは理由と次の一手を出す（絞り込みで 0 件、横断でまだ取り込んでいない）
    const active = activeFilterNames();
    const cross = S.project.kind === 'cross';
    const allN = ((S.facets || {}).counts || {}); const total = (allN.new || 0) + (allN.auto || 0) + (allN.verified || 0);
    const extOn = extFilterList().length > 0 && total > 0;       // 「表示する拡張子」で絞っている（絞り込みの解除では外れないので、ここで外せるようにする）
    const extHtml = extOn ? `<div class="empty-ext">${esc(t('ext_empty').replace('{v}', extFilterText()))}<button type="button" class="small" id="emptyExt">${esc(t('ext_show_all'))}</button></div>` : '';
    ul.innerHTML = `<li class="empty">${active.length ? `${esc(t('empty_filtered'))}<div class="info">${esc(active.join(' · '))}</div><button type="button" class="small" id="emptyClear">${esc(t('empty_clear'))}</button>${extHtml}`
      : (extOn ? extHtml : (cross && !total ? `${esc(t('empty_cross'))}<button type="button" class="small" id="emptyCross">${esc(t('cross'))}</button>` : esc(t('empty_none'))))}</li>`;
    const b = ul.querySelector('#emptyClear'); if (b) b.onclick = clearFilters;
    const x = ul.querySelector('#emptyExt'); if (x) x.onclick = () => setExtFilter([]);
    const c = ul.querySelector('#emptyCross'); if (c) c.onclick = () => crossDialog();
  }
}
function renderItemPos() {   // いまの一覧（フォルダ・絞り込み）の中で何番目か
  const el = $('#itemPos'); if (!el) return;
  const ok = S.cur && S.curIndex >= 0 && S.total;
  el.classList.toggle('hidden', !ok);
  if (ok) el.textContent = `${S.curIndex + 1} / ${S.total}`;
}
function scrollToIndex(i) {
  renderItemPos();
  const ul = $('#itemList');
  if (i < 0) return;
  const top = i * VLIST.height, bottom = top + VLIST.height;
  if (top < ul.scrollTop) ul.scrollTop = top; else if (bottom > ul.scrollTop + ul.clientHeight) ul.scrollTop = bottom - ul.clientHeight;
  renderWindow(true);
}
function patchRow(row) {   // 保存したあとに一覧の行だけ直す（ページを読み直さない）
  for (const [p, page] of S.pages) { const i = page.findIndex(r => r.id === row.id); if (i >= 0) { page[i] = Object.assign({}, page[i], row); } }
  renderWindow(true);
}

// ---------- 一覧の複数選択と、まとめて印・削除 ----------
// 操作（ファイルの一覧と同じ）:
//   クリック              その行を開く（選択は解除）
//   Ctrl+クリック         1 本ずつ足す・外す。押した行が、次の範囲の起点になる（選び始めるときは、いま開いている行も選択に入る）
//   Shift+クリック        起点（前に Ctrl+クリックした行。なければ、いま開いている行）から、押した行までを選ぶ。押し直すと、範囲はその行までに変わる（伸びも縮みもする）
//   Ctrl+Shift+クリック   前の選択を残して、範囲を足す
//   Shift+↑ / Shift+↓    範囲を 1 行ずつ伸ばす・縮める
//   Ctrl+A                いまの一覧（絞り込みに当てはまる全部）を選ぶ。Esc で解除
// 以前の Shift+クリックは、押すたびに全部の id をサーバーに聞いていたので遅く、範囲は足されるだけで縮められなかった。行を押すと、ブラウザの文字の選択も付いていた。
// いまは、読み込んである行にはすぐに印を付け、id の並びは一覧を読み直すまで覚えておく。印の付け外しでは、行を作り直さない（サムネイルがちらつかない）
function dropNativeSelection() { try { const sel = window.getSelection(); if (sel && !sel.isCollapsed) sel.removeAllRanges(); } catch (e) { /* そのまま */ } }
function paintSelection() { document.querySelectorAll('#itemList li.item[data-id]').forEach(li => li.classList.toggle('selected', S.picked.has(parseInt(li.dataset.id)))); }
function selChanged() { renderSelection(); paintSelection(); }
function clearSelection(redraw) {
  if (!S.picked.size && S.selAnchor < 0) return;
  S.picked.clear(); S.selAnchor = -1; S.selFocus = -1; S.selBase = null; S.selSeq++;
  renderSelection(); if (redraw) paintSelection();
}
/* いまの一覧（絞り込み・並べ方）の id を、並びの順に。fresh = 覚えているものを使わずに聞き直す */
function listIds(fresh) {
  const token = S.listToken;
  if (!fresh && S.idCache.token === token && S.idCache.promise) return S.idCache.promise;
  const c = { token, ids: null, promise: null };
  c.promise = api(`/api/items/ids?${listQuery()}`).then(r => { c.ids = r.ids || []; return c.ids; });
  c.promise.catch(() => { if (S.idCache === c) S.idCache = { token: -1, promise: null, ids: null }; });
  S.idCache = c;
  return c.promise;
}
async function currentIds() { return listIds(true); }
function toggleSelect(id, i) {
  dropNativeSelection();
  // 選び始め: いま開いている行（一覧に見えているもの）も選択に入れる。確定・★ などは開いている対象にも付くので、見た目と中身を合わせる
  if (!S.picked.size && S.cur && S.cur.id !== id && S.curIndex >= 0 && (rowAt(S.curIndex) || {}).id === S.cur.id) S.picked.add(S.cur.id);
  if (S.picked.has(id)) S.picked.delete(id); else S.picked.add(id);
  S.selAnchor = i; S.selFocus = i; S.selBase = new Set(S.picked); S.selSeq++;
  selChanged();
}
/* 起点から i までを選ぶ。add = 起点を決めたときの選択（selBase）に足す（Ctrl+Shift）。そうでなければ、範囲だけにする */
function selectRange(i, add) {
  dropNativeSelection();
  const a = S.selAnchor >= 0 ? S.selAnchor : (S.curIndex >= 0 ? S.curIndex : i);
  S.selAnchor = a;
  const lo = Math.min(a, i), hi = Math.max(a, i);
  const base = add ? new Set(S.selBase || []) : new Set();
  const seq = ++S.selSeq, token = S.listToken;
  const have = S.idCache.token === token ? S.idCache.ids : null;
  let whole = true;                          // 範囲の行が、全部読み込んであるか
  const apply = ids => {
    const next = new Set(base);
    for (let k = lo; k <= hi; k++) {
      const id = ids ? ids[k] : (rowAt(k) || {}).id;
      if (id != null) next.add(id); else if (!ids) whole = false;
    }
    S.picked = next; S.selFocus = i;
    selChanged();
  };
  apply(have);                               // すぐに印を付ける（読み込んである行、または覚えている並びで）
  if (have || whole) return;
  listIds().then(ids => { if (seq === S.selSeq && token === S.listToken) apply(ids); }).catch(e => toast(e.message, 'error'));      // 読み込んでいない行は、並びが届いてから
}
/* Shift+↑ / Shift+↓: 範囲の端を 1 行動かす */
function extendSelection(step) {
  if (!S.total) return;
  const a = S.selAnchor >= 0 ? S.selAnchor : S.curIndex;
  if (a < 0) return;
  const from = S.selFocus >= 0 ? S.selFocus : a;
  const to = Math.max(0, Math.min(S.total - 1, from + step));
  selectRange(to, false);
  const ul = $('#itemList'), top = to * VLIST.height;
  if (top < ul.scrollTop) ul.scrollTop = top; else if (top + VLIST.height > ul.scrollTop + ul.clientHeight) ul.scrollTop = top + VLIST.height - ul.clientHeight;
}
async function selectAll() {
  if (!S.project || !S.total) return;
  dropNativeSelection();
  const seq = ++S.selSeq, token = S.listToken;
  const set = ids => { S.picked = new Set(ids); S.selBase = new Set(ids); if (S.selAnchor < 0) S.selAnchor = S.curIndex >= 0 ? S.curIndex : 0; S.selFocus = -1; selChanged(); };
  const loaded = []; for (const [, page] of S.pages) page.forEach(r => { if (r) loaded.push(r.id); });
  set(loaded);                               // 読み込んである行には、すぐに印を付ける
  try {
    const ids = await listIds(true);          // 全部の id は、聞き直す（一覧を読み込んだあとに増えた動画も入るように）
    if (seq === S.selSeq && token === S.listToken) set(ids);
  } catch (e) { toast(e.message, 'error'); }
}
function renderSelection() {
  renderSelectionNote();
  const bar = $('#selBar'); if (!bar) return;
  const n = S.picked.size;
  bar.classList.toggle('hidden', !n);
  if (n) { $('#selInfo').textContent = `${n} ${t('sel_n')}`; bar.title = t('sel_help'); }
  const sb = $('#selBar'); if (sb && sb.dataset.wired) return;
  sb.dataset.wired = '1';
  $('#selFav').onclick = () => bulkAction('favorite');
  $('#selUnfav').onclick = () => bulkAction('unfavorite');
  $('#selExcl').onclick = () => bulkAction('exclude');
  $('#selIncl').onclick = () => bulkAction('include');
  $('#selDel').onclick = () => deleteItems([...S.picked]);
  $('#selClear').onclick = () => clearSelection(true);
}
async function bulkAction(action, ids) {
  ids = ids || [...S.picked];
  if (!ids.length) return;
  try {
    const r = await api('/api/items/bulk', { ids, action });
    const patch = action === 'favorite' ? { favorite: 1 } : action === 'unfavorite' ? { favorite: 0 } : action === 'exclude' ? { train_exclude: 1 } : { train_exclude: 0 };
    const set = new Set(ids);
    for (const [, page] of S.pages) page.forEach((row, k) => { if (row && set.has(row.id)) page[k] = Object.assign({}, row, patch); });
    if (S.cur && set.has(S.cur.id)) { Object.assign(S.cur, patch); renderFav(S.cur); }
    renderWindow(true);
    toast(`${r.n} ${t('sel_done')}`);
    refreshFacets();
  } catch (e) { toast(e.message, 'error'); }
}
async function deleteItems(ids) {
  if (!ids.length) return;
  const cross = S.project && S.project.kind === 'cross';
  const ok = await confirmModal(t(cross ? 'del_title_cross' : 'del_title'), `<div>${ids.length} ${t('items')}</div><div class="note">${esc(t(cross ? 'del_help_cross' : 'del_help'))}</div>`, t(cross ? 'del_n_cross' : 'del_n'), true);
  if (!ok) return;
  showOverlayLater(t('loading'));
  try {
    const r = await api('/api/items/bulk', { ids, action: 'delete', to_trash: true });
    hideOverlay();
    const set = new Set(ids);
    if (S.cur && set.has(S.cur.id)) { stopMedia(); S.cur = null; S.detail = null; S.curIndex = -1; $('#judgePanel').classList.add('hidden'); $('#headBtns').classList.add('hidden'); $('#itemName').textContent = t('no_item'); $('#itemMeta').textContent = ''; renderItemPos(); }
    clearSelection(false);
    toast(`${r.n} ${t('del_done')}` + (r.failed ? `　${r.failed} ${t('del_failed')}` : ''), r.failed ? 'error' : undefined);
    if (r.errors && r.errors.length) console.warn(r.errors);
    await refreshFacets(); await reloadList(true);
  } catch (e) { hideOverlay(); toast(e.message, 'error'); }
}
/* 右クリックの品書き: 行が選択に入っていれば選択全部に、そうでなければその行だけに効く */
function showCtxMenu(x, y, id, i, rowObj) {
  const m = $('#ctxMenu'); if (!m) return;
  const ids = S.picked.has(id) ? [...S.picked] : [id];
  const row = rowObj || rowAt(i) || {};
  const many = ids.length > 1;
  const items = [
    !many && !rowObj && ['open', t('ctx_open')],
    [many || !row.favorite ? 'favorite' : 'unfavorite', many || !row.favorite ? t('ctx_fav') : t('ctx_unfav')],
    !isLite() && [many || !row.train_exclude ? 'exclude' : 'include', many || !row.train_exclude ? t('ctx_excl') : t('ctx_incl')],
    many && ['unfavorite', t('ctx_unfav')], many && !isLite() && ['include', t('ctx_incl')],
    ['all', t('ctx_sel_all')], 'hr',
    ['export', `${t('ctx_export')} (${ids.length})`], ['videos', `${t('ctx_videos')} (${ids.length})`],
    !many && ['reveal', t('ctx_reveal')], 'hr',
    ['delete', `${t(S.project && S.project.kind === 'cross' ? 'ctx_del_cross' : 'ctx_del')}${many ? ` (${ids.length})` : ''}`, 'danger'],
  ].filter(Boolean);
  m.innerHTML = items.map(it => it === 'hr' ? '<hr>' : `<div data-act="${it[0]}" class="${it[2] || ''}">${esc(it[1])}</div>`).join('');
  m.classList.remove('hidden');
  const mw = m.offsetWidth || 200, mh = m.offsetHeight || 150;
  m.style.left = Math.min(x, window.innerWidth - mw - 4) + 'px';
  m.style.top = Math.min(y, window.innerHeight - mh - 4) + 'px';
  m.onclick = e => {
    const d = e.target.closest('[data-act]'); if (!d) return;
    hideCtxMenu();
    const act = d.dataset.act;
    if (act === 'open') openItem(id, i >= 0 ? i : undefined);
    else if (act === 'all') selectAll();
    else if (act === 'export') exportDialog({ ids });
    else if (act === 'videos') videoExportDialog(ids);
    else if (act === 'reveal') revealItem(id);
    else if (act === 'delete') deleteItems(ids);
    else bulkAction(act, ids);
  };
  setTimeout(() => { document.addEventListener('mousedown', ctxOutside); document.addEventListener('keydown', ctxKey); }, 0);
}
function ctxOutside(e) { if (!e.target.closest('#ctxMenu')) hideCtxMenu(); }
function ctxKey(e) { if (e.key === 'Escape') { e.preventDefault(); hideCtxMenu(); } }
function hideCtxMenu() { const m = $('#ctxMenu'); if (m) m.classList.add('hidden'); document.removeEventListener('mousedown', ctxOutside); document.removeEventListener('keydown', ctxKey); }
/* 元のフォルダを開く: その対象のファイルがあるフォルダを OS のファイル管理で開く（Windows はエクスプローラーでそのファイルを選んだ状態に） */
async function revealItem(id) {
  try { await api(`/api/items/${id}/reveal`, {}); } catch (e) { toast(e.message, 'error'); }
}
async function toggleExclude() {
  if (!S.cur) return;
  const on = !S.cur.train_exclude;
  if (S.picked.size) { await bulkAction(on ? 'exclude' : 'include', selectionIds()); return; }       // 選択中は選択した全部に
  try { await api(`/api/items/${S.cur.id}/exclude`, { on }); S.cur.train_exclude = on ? 1 : 0; renderFav(S.cur); patchRow({ id: S.cur.id, train_exclude: S.cur.train_exclude }); refreshFacets(); } catch (e) { toast(e.message, 'error'); }
}

// ---------- 対象を開く ----------
async function openItem(id, index) {
  if (S.busy) return;
  if (typeof stayCanLeave === 'function' && !stayCanLeave()) return;      // 有効範囲を直している途中なら終える（もう保存してある）。滞在時間の入力は、ここで保存する
  const token = ++S.playToken;
  S.cur = { id }; S.curIndex = (index != null && index >= 0) ? index : S.curIndex;
  renderWindow(true);
  showOverlayLater(t('loading'));
  let d;
  try { d = await api(`/api/items/${id}`); } catch (e) { hideOverlay(); toast(e.message, 'error'); return; }
  if (token !== S.playToken) return;
  S.cur = d; S.detail = d;
  if (index == null || index < 0) { api(`/api/items/${id}/index?${listQuery()}`).then(r => { if (S.cur && S.cur.id === id && r.index != null) { S.curIndex = r.index; scrollToIndex(r.index); } }).catch(() => {}); }
  else scrollToIndex(index);
  renderItemHead(d);
  loadJudgement(d);
  loadBoxes(d);
  loadCrops(d);
  if (typeof stayOpen === 'function') stayOpen(d);      // 有効範囲と、滞在時間の手動計測（右の欄に出しているときだけ読む）
  await showMedia(d, token);
}
function renderItemHead(d) {
  $('#itemName').textContent = d.name;
  const dt = d.datetime ? `${d.datetime}${d.datetime_source === 'mtime' ? ' (mtime)' : ''}${d.datetime_corrected ? ` → ${d.datetime_corrected} (${t('corrected')} ${fmtOffset(d.time_offset_sec)})` : ''}` : '';
  const meta = [d.station, d.season, dt, d.kind === 'video' ? `${fmtDur(d.duration)} · ${d.width || '?'}×${d.height || '?'} · ${d.fps ? d.fps.toFixed(1) + ' fps' : ''}` : `${d.width || '?'}×${d.height || '?'}`, d.rel_path];
  $('#itemMeta').textContent = meta.filter(Boolean).join(' · ');
  $('#itemMeta').title = $('#itemMeta').textContent;             // 背の低い窓では 1 行に切り詰めるので、全文を出せるように
  $('#judgePanel').classList.remove('hidden');
  renderFav(d);
  renderDetInfo(d);
}
function renderDetInfo(d) { /* 人と AI の判定は右の欄の 2 つの箱（judge.js の renderJudgeBoxes）に出す */ }
function fmtOffset(sec) {
  if (sec == null) return '';
  const s = Math.abs(sec), sign = sec < 0 ? '−' : '+';
  const d = Math.floor(s / 86400), h = Math.floor((s % 86400) / 3600), m = Math.floor((s % 3600) / 60), r = s % 60;
  return sign + (d ? d + 'd ' : '') + `${String(h).padStart(2, '0')}:${String(m).padStart(2, '0')}:${String(r).padStart(2, '0')}`;
}
function renderFav(d) {
  const b = $('#btnFav'); $('#headBtns').classList.remove('hidden'); b.textContent = d.favorite ? '★' : '☆'; b.classList.toggle('on', !!d.favorite);
  const x = $('#btnExcl'); if (x) { x.classList.toggle('on', !!d.train_exclude); x.title = d.train_exclude ? t('excl_on_tip') : t('excl_tip'); }
}
async function toggleFavorite() {
  if (!S.cur) return;
  const on = !S.cur.favorite;
  if (S.picked.size) { await bulkAction(on ? 'favorite' : 'unfavorite', selectionIds()); return; }     // 選択中は選択した全部に
  try { await api(`/api/items/${S.cur.id}/favorite`, { on }); S.cur.favorite = on ? 1 : 0; renderFav(S.cur); patchRow({ id: S.cur.id, favorite: S.cur.favorite }); refreshFacets(); } catch (e) { toast(e.message, 'error'); }
}
function selectionIds() {   // 選択した対象（いま開いている対象も含める）
  const ids = new Set(S.picked); if (S.cur) ids.add(S.cur.id); return [...ids];
}
function renderSelectionNote() {   // 右の欄: 選択中なら「n 枚に付きます」と出す
  const el = $('#selNote'); if (!el) return;
  const n = S.picked.size ? selectionIds().length : 0;
  el.classList.toggle('hidden', !n);
  if (n) el.textContent = `${n} ${t('sel_apply_note')}`;
}
async function neighborIds(n) {   // いまの対象の次の n 件の id（先に変換しておくため）
  const out = [];
  if (S.curIndex < 0) return out;
  for (let i = S.curIndex + 1; i <= S.curIndex + n && i < S.total; i++) { const r = await rowAtAsync(i); if (r && r.kind === 'video') out.push(r.id); }
  return out;
}
async function goStep(step) {
  if (!S.cur) { if (S.total) { const r = await rowAtAsync(0); if (r) openItem(r.id, 0); } return; }
  let r = null, idx = S.curIndex;
  if (idx >= 0) { const cand = await rowAtAsync(idx + step); if (cand) { r = cand; idx = idx + step; } }
  if (!r) {
    const d = await api(`/api/items/${S.cur.id}/neighbor?${listQuery({ step })}`).catch(() => null);
    if (d && d.item) { r = d.item; idx = -1; }
  }
  if (!r) { toast(step > 0 ? t('last_item') : t('first_item')); return; }
  openItem(r.id, idx);
}

// ---------- ジョブの表示 ----------
function jobLine(j) {
  if (!j) return '';
  const pct = j.total ? Math.round(100 * (j.done + j.skipped + j.failed) / j.total) : 0;
  const rem = j.remain != null && j.state === 'running' ? ` · ${Math.round(j.remain / 60)} min` : '';
  return `${esc(j.label)}: ${j.done + j.skipped}/${j.total}${j.failed ? ' ✗' + j.failed : ''} (${pct}%)${rem}`;
}
function renderJobs(jobs) {
  if (!jobs) return;
  const cur = (jobs.ml && jobs.ml.current) || (jobs.archive && jobs.archive.current) || (jobs.bg && jobs.bg.current) || (jobs.cross && jobs.cross.current) || (jobs.transcode && jobs.transcode.current);
  const el = $('#jobInfo');
  const nq = ['ml', 'archive', 'bg', 'cross', 'transcode'].reduce((a, k) => a + (((jobs[k] || {}).queued || []).length), 0);
  $('#jobText').textContent = cur ? `${jobLine(cur)}${nq ? ` · +${nq}` : ''}` : t('jb_title');
  el.classList.toggle('on', !!cur);
  const pct = cur && cur.total ? Math.round(100 * (cur.done + cur.skipped + cur.failed) / cur.total) : 0;
  $('#jobBar').style.width = `${pct}%`;
  el.title = cur ? `${jobLine(cur)}${cur.current ? '\n' + cur.current : ''}${cur.message ? '\n' + cur.message : ''}` : t('jobs_tip');
  const tc = new Set(jobs.transcoding || []);
  if ([...tc].join() !== [...S.transcoding].join()) { S.transcoding = tc; renderWindow(true); }
  const metaDone = jobs.bg && !jobs.bg.current && jobs.bg.recent && jobs.bg.recent[0] && (Date.now() / 1000 - (S._lastJobSeen || 0) > 0);
  if ((jobs.bg && jobs.bg.current) || (jobs.archive && jobs.archive.current) || (jobs.ml && jobs.ml.current) || (jobs.cross && jobs.cross.current)) S._bgWasRunning = true;
  else if (S._bgWasRunning) { S._bgWasRunning = false; refreshFacets().then(() => reloadList(true)); if (S.cur) refreshCurrent(); }
  if (jobs.ml && jobs.ml.current && jobs.ml.current.done !== S._mlDone) {      // 検出が進んだら一覧の自動判定の表示を更新（2 秒ごと）
    S._mlDone = jobs.ml.current.done;
    if (Date.now() - (S._mlRefresh || 0) > 5000) { S._mlRefresh = Date.now(); refreshFacets().then(() => reloadList(true)); }
  }
  // 窓ごとの進み具合の表示。1 つの窓の表示で失敗しても、ほかの窓・2 秒ごとの状況・プロジェクトを開く処理（setSnapshot から呼ばれる）は止めない
  const each = fn => { try { fn(jobs); } catch (e) { console.warn(fn.name, e); } };
  if (typeof archiveOnJobs === 'function') each(archiveOnJobs);
  if (typeof detectOnJobs === 'function') each(detectOnJobs);
  if (typeof trainOnJobs === 'function') each(trainOnJobs);
  if (typeof yoloOnJobs === 'function') each(yoloOnJobs);
  if (typeof yoloExportOnJobs === 'function') each(yoloExportOnJobs);
  if (typeof subsetOnJobs === 'function') each(subsetOnJobs);
  if (typeof filesOutOnJobs === 'function') each(filesOutOnJobs);
  if (typeof crossOnJobs === 'function') each(crossOnJobs);
}
async function pollJobs() {
  try {
    const j = await api('/api/jobs');
    if (j.build && S.build && j.build !== S.build) { location.reload(); return; }     // サーバーが起動し直された（プログラムの入れ替え）→ 画面も読み直す
    if (j.build) S.build = j.build;
    renderJobs(j);
  } catch (e) { /* 終了中など */ }
}
function startJobsPolling() { clearInterval(S.jobsTimer); S.jobsTimer = setInterval(pollJobs, 2000); }

// ---------- プロジェクト ----------
async function openProjectPath(path, create, kind) {
  // 返り値: 開けたら true。失敗（フォルダがない、など）は toast に出して false（「プロジェクトを開く」の窓はそのまま残り、やり直せる）
  if (!path) return false;
  if (typeof stayBeforeProject === 'function' && !await stayBeforeProject()) return false;      // 滞在時間の入力の途中のものを、いまのプロジェクトに保存してから
  showOverlay(t('loading'));
  try {
    const r = await api('/api/project/open', { path, create: !!create, kind: kind || undefined });
    if (r.needs_create) {                       // プロジェクトがなければ作って開く（確認しない）
      toast(t('created_project'));
      return openProjectPath(path, true);
    }
    if (r.needs_root) {
      hideOverlay();
      toast(t('need_root'), 'error');
      const p = await pickPath('folder');
      if (p) { const r2 = await api('/api/project/root', { path: p }); setSnapshot(r2.state); }
      else return false;
    } else setSnapshot(r.state);
    if (modalOpen()) closeModal();              // 「プロジェクトを開く」の窓が開いたままなら閉じる
    S.cur = null; S.curIndex = -1; $('#judgePanel').classList.add('hidden'); $('#itemName').textContent = t('no_item'); $('#itemMeta').textContent = ''; renderItemPos();
    stopMedia();
    await reloadList();
    hideOverlay();
    startJobsPolling();
    if (S.project && S.project.kind === 'cross' && !S.total && typeof crossDialog === 'function') crossDialog();   // 横断で対象がまだなければ、参照先とカタログの窓から
    return true;
  } catch (e) { hideOverlay(); toast(e.message, 'error'); return false; }
}
async function pickPath(kind, initial, name) {
  try { const r = await api('/api/dialog', { kind, initial, name }); return r.path; } catch (e) { toast(e.message, 'error'); return null; }
}

// ---------- 配線 ----------
// ---------- 境界のドラッグ（左の一覧の幅、右の欄の幅、フォルダの木の高さ）。localStorage に残す ----------
function wireSplitters() {
  const root = document.documentElement;
  const load = () => { try { const v = JSON.parse(localStorage.getItem('tn_layout') || '{}'); if (v.left) root.style.setProperty('--left-w', v.left + 'px'); if (v.right) root.style.setProperty('--right-w', v.right + 'px'); if (v.tree) root.style.setProperty('--tree-h', v.tree + 'px'); } catch (e) { /* */ } };
  const save = patch => { try { const v = Object.assign(JSON.parse(localStorage.getItem('tn_layout') || '{}'), patch); localStorage.setItem('tn_layout', JSON.stringify(v)); } catch (e) { /* */ } };
  load();
  const drag = (el, rows, onMove) => {
    if (!el) return;
    el.addEventListener('mousedown', e => {
      e.preventDefault(); el.classList.add('on'); document.body.classList.add('resizing'); document.body.classList.toggle('rows', rows);
      const move = ev => onMove(ev);
      const up = () => { el.classList.remove('on'); document.body.classList.remove('resizing', 'rows'); document.removeEventListener('mousemove', move); document.removeEventListener('mouseup', up); if (typeof renderWindow === 'function') renderWindow(true); if (typeof fitVideoBar === 'function') fitVideoBar(); };
      document.addEventListener('mousemove', move); document.addEventListener('mouseup', up);
    });
    el.addEventListener('dblclick', () => { onMove(null); if (typeof renderWindow === 'function') renderWindow(true); if (typeof fitVideoBar === 'function') fitVideoBar(); });     // ダブルクリックで既定に戻す
  };
  drag($('#splitLeft'), false, ev => { if (!ev) { root.style.removeProperty('--left-w'); save({ left: 0 }); return; } const w = Math.max(200, Math.min(ev.clientX, window.innerWidth - 500)); root.style.setProperty('--left-w', w + 'px'); save({ left: w }); });      // 既定の幅は style.css（窓の幅から決まる）
  drag($('#splitRight'), false, ev => { if (!ev) { root.style.removeProperty('--right-w'); save({ right: 0 }); return; } const w = Math.max(240, Math.min(window.innerWidth - ev.clientX, window.innerWidth - 500)); root.style.setProperty('--right-w', w + 'px'); save({ right: w }); });
  drag($('#splitTree'), true, ev => { const top = $('#listPane').getBoundingClientRect().top; const h = ev ? Math.max(40, Math.min(ev.clientY - top, window.innerHeight * 0.7)) : null; root.style.setProperty('--tree-h', h ? h + 'px' : '36vh'); save({ tree: h || 0 }); });
}

function wire() {
  wireSplitters();
  $('#btnOpen').onclick = () => openProjectDialog();
  $('#pathInput').addEventListener('keydown', e => { if (e.key === 'Enter') { const p = $('#pathInput').value.trim(); if (p) openProjectPath(p); } });
  $('#btnRescan').onclick = async () => { if (!S.project) return; await api('/api/project/rescan', {}); toast(t('rescan') + '…'); };
  $('#btnCross').onclick = () => S.project && crossDialog();
  $('#btnArchive').onclick = () => S.project && archiveDialog();
  $('#btnArchive').classList.toggle('hidden', !SHOW_ARCHIVE);        // いったん外した（SHOW_ARCHIVE）。プロジェクトを開く前から出さない
  $('#btnSpecies').onclick = () => S.project && speciesDialog();        // 種リスト（種の登録。目で判別するときの選択肢と、自動判定が付ける種の候補。確認事項 149 回目）
  $('#btnDetect').onclick = () => S.project && detectDialog();
  $('#btnDetectOnly').onclick = () => S.project && detectDialog({ classifier: 'none', detect_only: true });     // MegaDetector だけ（枠を付けて目視する人向け。プロジェクトの分類器の設定は変えない）
  $('#btnTrain').onclick = () => S.project && trainDialog();
  $('#btnImport').onclick = () => S.project ? importDialog('csv') : toast(t('tl_open_first'), 'error');
  $('#btnTimelapse').onclick = () => S.project ? timelapseDialog() : toast(t('tl_open_first'), 'error');
  $('#btnExport').onclick = () => S.project && exportDialog();
  $('#btnMerge').onclick = () => S.project && mergeDialog();
  $('#btnSettings').onclick = () => settingsDialog();
  $('#jobInfo').onclick = () => jobsDialog();
  $('#btnLang').onclick = async () => { const lang = LANG === 'ja' ? 'en' : 'ja'; S.settings = await api('/api/settings', { language: lang }); LANG = lang; applyLang(); renderFilters(); renderWindow(true); renderCounts(); renderTree(); if (S.cur) { renderItemHead(S.cur); renderSpeciesPanel(); renderFieldsPanel(); } renderTarget(); if (typeof layoutChanged === 'function') layoutChanged(true); if (typeof renderStay === 'function') { renderStay(); stayConfirmLabel(); if (AE.on) aeButtons(); } };
  $('#btnQuit').onclick = quitApp;
  ['fSeason', 'fBatch', 'fStatus', 'fAssignee'].forEach(id => {
    $('#' + id).addEventListener('change', () => { S.filter[id.slice(1).toLowerCase()] = $('#' + id).value; saveUi(); reloadList(); });
  });
  $('#fStation').addEventListener('change', () => { stationChosen($('#fStation').value); saveUi(); renderTree(); renderFilters(); reloadList(); });      // フォルダの木とそろえる
  // 絞り込みの品書き（種、表示する拡張子）: ボタンで開け閉め。外を押すか Esc で閉じる。片方を開けたら、もう片方は閉じる
  const pops = ['#fSpeciesPop', '#fExtPop'];
  const closePops = except => pops.forEach(sel => { if (sel !== except) $(sel).classList.add('hidden'); });
  $('#fSpecies').onclick = e => { e.stopPropagation(); closePops('#fSpeciesPop'); $('#fSpeciesPop').classList.toggle('hidden'); if (typeof fitMsel === 'function') fitMsel($('#fSpeciesPop')); };
  $('#fExt').onclick = e => { e.stopPropagation(); closePops('#fExtPop'); if ($('#fExtPop').classList.contains('hidden')) { if (S.project) openExtFilter(); } else $('#fExtPop').classList.add('hidden'); };
  pops.forEach(sel => { $(sel).onclick = e => e.stopPropagation(); });
  document.addEventListener('click', () => closePops());
  document.addEventListener('keydown', e => { if (e.key === 'Escape' && pops.some(sel => !$(sel).classList.contains('hidden'))) { closePops(); e.stopPropagation(); } }, true);
  // 絞り込みの欄で選んだあと、フォーカスを欄に残さない（残ると、Space・矢印・Ctrl+A などのキーが欄に取られて、再生や一覧の選択に届かない）
  document.querySelectorAll('.list-tools select, .list-tools input[type=checkbox]').forEach(el => el.addEventListener('change', () => el.blur()));
  $('#fFav').addEventListener('change', () => { S.filter.favorite = $('#fFav').checked ? '1' : ''; saveUi(); reloadList(); });
  $('#fDet').addEventListener('change', () => { const v = $('#fDet').value; S.filter.flag = v === 'low' ? 'low' : ''; S.filter.exclude = v === 'excl' ? '1' : ''; S.filter.boxes = v.startsWith('box:') ? v.slice(4) : ''; S.filter.agree = v.startsWith('cmp:') ? v.slice(4) : ''; S.filter.stay = v.startsWith('stay:') ? v.slice(5) : ''; S.filter.det = (v === 'low' || v === 'excl' || v.startsWith('cmp:') || v.startsWith('box:') || v.startsWith('stay:')) ? '' : v; saveUi(); reloadList(); });
  let textTimer = null;
  $('#fText').addEventListener('input', () => { clearTimeout(textTimer); textTimer = setTimeout(() => { S.filter.text = $('#fText').value.trim(); saveUi(); reloadList(); }, 300); });
  $('#sortSel').addEventListener('change', () => { S.sort = $('#sortSel').value; saveUi(); reloadList(); });
  $('#sortDir').onclick = () => { S.desc = !S.desc; $('#sortDir').textContent = S.desc ? '↑' : '↓'; saveUi(); reloadList(); };
  $('#btnAssign').onclick = () => S.project && assignDialog();
  $('#btnBulk').onclick = () => S.project && bulkDialog();
  $('#btnAgree').onclick = () => S.project && evalDialog({});
  $('#btnExcl').onclick = toggleExclude;
  $('#viewWrap').addEventListener('contextmenu', e => {      // 再生の画面を右クリック: いま開いている対象に（選択に入っていれば選択全部に）同じ品書き
    if (!S.cur || (typeof BE !== 'undefined' && BE.on) || (typeof AE !== 'undefined' && AE.on)) return;
    e.preventDefault();
    showCtxMenu(e.clientX, e.clientY, S.cur.id, S.curIndex, S.cur);
  });
  renderSelection();
  $('#modalBack').onclick = () => { if (!S.modalLocked) closeModal(); };
  document.addEventListener('keydown', onKey);
  wirePlayer();
  wireCrops();
  wireJudge();
  if (typeof wireStay === 'function') wireStay();
}
function inInput(e) { const tg = e.target; return tg && (tg.tagName === 'INPUT' || tg.tagName === 'TEXTAREA' || tg.tagName === 'SELECT' || tg.isContentEditable); }
/* 文字を打つ欄か（Ctrl+A で、その欄の文字を全部選ぶのが正しい所）。チェック・つまみ・選ぶ欄（select）・ボタンは違う */
function isTextEntry(el) {
  if (!el || !el.tagName) return false;
  if (el.tagName === 'TEXTAREA' || el.isContentEditable) return true;
  return el.tagName === 'INPUT' && !['checkbox', 'radio', 'range', 'button', 'submit', 'reset', 'file', 'color', 'image'].includes(String(el.type || 'text').toLowerCase());
}
function onKey(e) {
  const key0 = e.key || '';
  // Ctrl+A: 文字を打つ欄の中では、その欄の文字（ブラウザのまま）。それ以外では、一覧の全選択。ブラウザの「すべて選択」（画面じゅうの文字が青くなる）は、どこでもさせない。
  // 以前は、絞り込みの欄（select）やチェックにフォーカスが残っていると、一覧は選ばれずに、画面じゅうの文字が選択されていた
  if ((e.ctrlKey || e.metaKey) && !e.altKey && key0.toLowerCase() === 'a' && !isTextEntry(e.target)) {
    e.preventDefault();
    if (!modalOpen() && !e.shiftKey) { if (inInput(e) && e.target.blur) e.target.blur(); selectAll(); }
    return;
  }
  if (modalOpen()) { if (e.key === 'Escape') { closeModal(); e.preventDefault(); } return; }
  if (e.key === 'Enter' && (e.ctrlKey || e.metaKey) && inInput(e)) { e.preventDefault(); confirmAndNext(); return; }
  // 絞り込みの欄（選ぶ欄、チェック）にフォーカスが残っていても、← → Enter PageUp PageDown は、いつもの意味にする（確認事項 185 回目）。
  // 欄を選び直すとフォーカスは外すが、開いて変えずに閉じたときなどは残る。残っていると、← → は欄の値（地点など）を変えてしまい、判定は保存されず、一覧が読み直される
  const stray = inInput(e) && !isTextEntry(e.target) && !!(e.target.closest && e.target.closest('.list-tools')) && !e.ctrlKey && !e.metaKey && !e.altKey && !e.shiftKey
    && ['ArrowLeft', 'ArrowRight', 'Enter', 'PageUp', 'PageDown'].includes(key0);
  if (stray) e.target.blur();
  else if (inInput(e)) { if (e.key === 'Escape') e.target.blur(); return; }
  if (typeof stayKey === 'function' && stayKey(e)) return;      // 「滞在時間」を出している間の動画: Shift+Enter = いまの再生位置を記録（侵入 → 退出）。ほかのキーの意味は変えない（stay.js）
  const k = e.key;
  if ((e.ctrlKey || e.metaKey) && k.toLowerCase() === 'z') { e.preventDefault(); undoLast(); return; }
  if (k === 'Escape' && S.picked.size) { e.preventDefault(); clearSelection(true); return; }
  if (e.shiftKey && !e.ctrlKey && !e.metaKey && !e.altKey && (k === 'ArrowUp' || k === 'ArrowDown')) { e.preventDefault(); extendSelection(k === 'ArrowDown' ? 1 : -1); return; }      // 一覧の選択を 1 行伸ばす・縮める
  if (k === 'Delete' && S.picked.size) { e.preventDefault(); deleteItems([...S.picked]); return; }
  if (e.ctrlKey || e.metaKey || e.altKey) return;
  if (k === ' ') { e.preventDefault(); togglePlay(); return; }
  if (k === 'ArrowLeft' || k === 'ArrowRight') { e.preventDefault(); confirmOrStep(k === 'ArrowRight' ? 1 : -1); return; }
  if ((k === 'ArrowUp' || k === 'ArrowDown') && S.cur && typeof cropStep === 'function' && CROPS.data) { e.preventDefault(); cropStep(k === 'ArrowDown' ? 1 : -1); return; }   // 学習に使う枠の前・次のフレームへ
  if (k.toLowerCase() === 'f' && !speciesKeyMap()['F']) { e.preventDefault(); toggleFavorite(); return; }
  if (k === ',' || k === '.') { e.preventDefault(); stepFrame(k === '.' ? 1 : -1); return; }
  if (k === 'Home' || k === 'End') { e.preventDefault(); seekEdge(k === 'End'); return; }      // 動画の先頭・最後へ
  if (k === '<' || k === '>') { e.preventDefault(); stepFrame(k === '>' ? 10 : -10); return; }
  if (k === 'PageDown') { e.preventDefault(); goStep(1); return; }
  if (k === 'PageUp') { e.preventDefault(); goStep(-1); return; }
  if (k === 'Enter') { e.preventDefault(); confirmAndNext(); return; }
  if (k === '[' || k === ']') { e.preventDefault(); cycleSpeed(k === ']' ? 1 : -1); return; }
  if (k.toLowerCase() === 'b' && !speciesKeyMap()['B'] && typeof cycleEnhance === 'function') { e.preventDefault(); cycleEnhance(); return; }     // 暗い動画の補正を順に
  if ((k === '-' || k === '+' || k === '=') && !speciesKeyMap()[k] && typeof stepEnhance === 'function') { e.preventDefault(); stepEnhance(k === '-' ? -1 : 1); return; }      // 補正を 1 段弱く・強く
  if (k.toLowerCase() === 'c' && !speciesKeyMap()['C']) { e.preventDefault(); copyPrevious(); return; }      // 1 つ前の記録を写す（C を種のキーにしていれば、種のほう）
  if (k.toLowerCase() === 'l' && !speciesKeyMap()['L']) { e.preventDefault(); $('#vbLoop').checked = !$('#vbLoop').checked; $('#vbLoop').dispatchEvent(new Event('change')); return; }
  if (k.length === 1) { const code = speciesKeyMap()[k.toUpperCase()]; if (code && S.cur) { e.preventDefault(); toggleSpecies(code); } }
}
async function quitApp() {
  if (!await confirmModal(t('quit'), `<div>${esc(t('quit_q'))}</div>`, t('quit'), true)) return;
  if (typeof manualFlush === 'function') { try { await areaEditEnd(); await manualFlush(); } catch (e) { /* 保存できなくても終了する */ } }      // 有効範囲と滞在時間の、入力の途中のものを保存してから
  try { await api('/api/quit', {}); } catch (e) { /* 止まるときに切れる */ }
  clearInterval(S.jobsTimer);
  document.body.innerHTML = `<div class="bye">${esc(t('bye'))}</div>`;
  setTimeout(() => window.close(), 500);
}

async function init() {
  wire();
  try {
    const snap = await api('/api/state');
    if (snap.ui && snap.ui.filter) { Object.assign(S.filter, snap.ui.filter); S.sort = snap.ui.sort || S.sort; S.desc = !!snap.ui.desc; S.treeOpen = snap.ui.treeOpen || {}; }
    setSnapshot(snap);
    $('#fText').value = S.filter.text || '';
    if (S.project && S.project.root) {
      await reloadList();
      await autoClearIfEmpty();
      if (snap.last_item) openItem(snap.last_item).catch(() => {});
    } else if (!S.project) {
      // 起動直後は前回のプロジェクトを裏で開いている途中かもしれないので、少し待って見直す
      setTimeout(async () => { const s2 = await api('/api/state'); if (s2.project) { setSnapshot(s2); await reloadList(); await autoClearIfEmpty(); if (s2.last_item) openItem(s2.last_item).catch(() => {}); } else openProjectDialog(); }, 1200);
    }
    startJobsPolling();
    edWantedNotice();
    spotRefresh(true);                 // 前の起動から続いている抜き取りの確認があれば、帯を出す
    setTimeout(stnMaybeAsk, 1500);
  } catch (e) { toast(e.message, 'error'); }
}
// 起動ファイルが、別の版（または新しいプログラム）で起動し直そうとしたが、処理が走っていて止めなかったとき（?wanted=…）: 画面で知らせる
function edWantedNotice() {
  let w = '';
  try { w = new URLSearchParams(location.search).get('wanted') || ''; } catch (e) { return; }
  if (!w) return;
  try { history.replaceState(null, '', location.pathname); } catch (e) { /* そのまま */ }
  const m = showModal(`<h3>${esc(t('ed_busy_title'))}</h3><div class="note">${esc(t('ed_busy_msg'))}</div><div class="form-row"><label>${esc(t('ed_busy_now'))}</label><span>${esc(t('ed_name_' + S.edition))}</span></div><div class="modal-actions"><button id="mCancel" class="primary">${esc(t('close'))}</button></div>`);
  m.querySelector('#mCancel').onclick = closeModal;
}
