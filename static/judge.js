'use strict';
/* 判定パネル: 種のチェックボックス（キー付き）、固定項目、種の行ごとの追加項目（＋で増やせる）、対象ごとの追加項目、メモ、確定・取り消し */

function speciesKeyMap() {
  const m = {};
  (S.species.fixed || []).forEach(s => { if (s.key) m[s.key.toUpperCase()] = s.code; });
  (S.species.species || []).forEach(s => { if (s.enabled && s.key) m[s.key.toUpperCase()] = s.code; });
  return m;
}

function loadJudgement(d) {
  S.sel = (d.judgements || []).map(j => j.species);
  S.spFields = {};
  (d.judgements || []).forEach(j => { S.spFields[j.species] = JSON.parse(JSON.stringify(j.fields || {})); });
  S.itemFields = JSON.parse(JSON.stringify(d.fields || {}));
  $('#noteInput').value = d.note || '';
  S.dirty = false;
  renderJudgeBoxes(d);
  renderSpeciesPanel();
  renderFieldsPanel();
  renderJudgeInfo(d);
}

/* 右の欄の上の 2 つの箱: 「人の判定」（緑）と「AI の判定」（青）を同じ作りで縦に並べる。
   人の判定 = 確認済みの判定、または Timelapse / CSV / 手動で付けた未確認の判定。AI の判定 = モデルの判定（auto_json） */
function humanJudgements(d) {
  return (d.judgements || []).filter(j => d.status === 'verified' || j.origin === 'csv' || j.origin === 'manual');
}
function humanSource(d) {
  const js = humanJudgements(d);
  if (d.status === 'verified') return `${t('st_verified')}${d.verified_by ? ' · ' + d.verified_by : ''}${d.recheck ? ' · ' + t('jb_rechecked') : ''}`;
  if (!js.length) return '';
  const m = js[0].model || '';
  const src = js[0].origin === 'csv' ? (/\.(ddb|tdb)$/i.test(m) ? 'Timelapse' : 'CSV') : t('jb_manual');
  return `${src} · ${t('jb_unverified')}`;
}
function renderJudgeBoxes(d) {
  const hb = $('#humanBox'), ab = $('#aiBox');
  const pc = v => (100 * (v || 0)).toFixed(0) + '%';
  // 人の判定
  const hj = humanJudgements(d);
  if (hj.length) {
    const chips = hj.map(j => `<span class="chip human">${esc(spLabel(j.species))}</span>`).join('');
    const hint = d.status === 'verified' ? '' : `<div class="info">${esc(t('auto_accept'))}</div>`;
    hb.innerHTML = `<div class="box-head"><span class="jtag human">${esc(t('cmp_human'))}</span><span>${esc(t('jb_human_title'))}</span><span class="info">${esc(humanSource(d))}</span></div>${chips}${hint}`;
    hb.classList.remove('hidden');
  } else { hb.classList.add('hidden'); hb.innerHTML = ''; }
  // AI の判定
  const aiOwn = !hj.length && (d.judgements || []).length && (d.judgements || []).every(j => j.origin === 'auto');   // 判定パネルに入っているのが AI の判定そのもの
  if (d.auto || aiOwn) {
    const list = d.auto || (d.judgements || []).map(j => ({ species: j.species, confidence: j.confidence }));
    const low = d.status !== 'verified' && d.flag === 'low';
    const chips = list.length ? list.map(a => `<span class="chip ai">${esc(spLabel(a.species))}${a.confidence != null ? ' ' + pc(a.confidence) : ''}</span>`).join('')
      : `<span class="chip ai low">${esc(t('det_low'))}</span>`;
    const mark = hj.length ? (d.agree === 1 ? `<span class="aimark ok">${esc(t('cmp_agree'))}</span>` : d.agree === 2 ? `<span class="aimark part">${esc(t('cmp_partial'))}</span>` : d.agree === 3 ? `<span class="aimark ng">${esc(t('cmp_disagree'))}</span>` : '') : '';
    const model = (d.auto_model || (d.cls && d.cls.model) || (d.det && d.det.model) || '').replace(/^kaggle:google\/speciesnet\/pyTorch\//, 'SpeciesNet ').replace(/\/1 \+ /, ' + ');
    const lines = [];
    if (d.det) {
      const x = d.det;
      const parts = [`${t('det_animal')} ${x.animal_frames}/${x.n_frames} (${pc(x.max_animal)})`];
      if (x.person_frames) parts.push(`${t('det_person')} ${x.person_frames} (${pc(x.max_person)})`);
      if (x.vehicle_frames) parts.push(`${t('det_vehicle')} ${x.vehicle_frames} (${pc(x.max_vehicle)})`);
      lines.push(`${esc(x.model || 'MegaDetector')}: ${esc(parts.join(' · '))}`);
    }
    if (d.cls && d.cls.probs) {
      const top = Object.entries(d.cls.probs).filter(([c, v]) => v >= 0.05).slice(0, 4).map(([c, v]) => `${spLabel(c)} ${pc(v)}`);
      if (top.length) lines.push(`SpeciesNet (${d.cls.n_crops || 0}): ${esc(top.join(' · '))}`);
    }
    const lowNote = low ? `<div class="flag-low">${esc(t(list.some(a => a.species === 'unknown') ? 'det_low_note2' : 'det_low_note'))}</div>` : '';
    const hint = (!hj.length && d.status !== 'verified') ? `<div class="info">${esc(list.length ? t('auto_accept') : t('det_low_accept'))}</div>` : '';
    const details = (model || lines.length) ? `<details class="jdet"><summary>${esc(t('jb_details'))}</summary>${model ? `<div class="info">${esc(model)}</div>` : ''}${lines.map(l => `<div class="info">${l}</div>`).join('')}</details>` : '';
    ab.innerHTML = `<div class="box-head"><span class="jtag ai">AI</span><span>${esc(t('jb_ai_title'))}</span>${mark}${details}</div>${chips}${lowNote}${hint}`;
    ab.classList.remove('hidden');
  } else { ab.classList.add('hidden'); ab.innerHTML = ''; }
}

function renderSpeciesPanel() {
  const grid = $('#speciesGrid'), fixed = $('#fixedRow');
  const enabled = (S.species.species || []).filter(s => s.enabled);
  const extra = S.sel.filter(c => { const s = spByCode(c); return s && !s.fixed && !s.enabled; }).map(c => spByCode(c));   // 「その他」から選んだ種
  const row = s => `<label class="${S.sel.includes(s.code) ? 'on' : ''}" data-code="${esc(s.code)}"><input type="checkbox" ${S.sel.includes(s.code) ? 'checked' : ''}> ${s.key ? `<span class="k">${esc(s.key)}</span>` : ''}<span>${esc(spName(s))}</span>${s.non_native ? '<span class="nn">*</span>' : ''}</label>`;
  grid.innerHTML = enabled.concat(extra).map(row).join('');
  if (!enabled.length && !extra.length && S.project) {       // 種が 1 つもない（英語の画面で作ったプロジェクトは、空から始まる）: 登録の入口を出す
    grid.innerHTML = `<div class="sp-none">${esc(t('sp_none'))} <button type="button" class="small" id="spNoneBtn">${esc(t('sr_title'))}</button></div>`;
    grid.querySelector('#spNoneBtn').onclick = () => speciesRegisterDialog({ selectAfter: true });
  }
  fixed.innerHTML = (S.species.fixed || []).map(row).join('');
  grid.querySelectorAll('label').forEach(l => { l.onclick = e => { e.preventDefault(); toggleSpecies(l.dataset.code); }; });
  fixed.querySelectorAll('label').forEach(l => { l.onclick = e => { e.preventDefault(); toggleSpecies(l.dataset.code); }; });
}

function toggleSpecies(code) {
  if (!S.cur) return;
  const i = S.sel.indexOf(code);
  if (i >= 0) S.sel.splice(i, 1);
  else {
    if (code === 'empty') S.sel = [];                 // 動物なしはほかと一緒に付けない
    else S.sel = S.sel.filter(c => c !== 'empty');
    S.sel.push(code);
    if (!S.spFields[code]) S.spFields[code] = SP_NO_FIELDS.includes(code) ? {} : defaultSpFields();
  }
  S.dirty = true;
  renderSpeciesPanel(); renderFieldsPanel();
  if (typeof staySpeciesChanged === 'function') staySpeciesChanged();      // 滞在時間の欄の種（2 種以上のとき）と案内を、いまの種に合わせる（stay.js）
}
const SP_NO_FIELDS = ['empty', 'area', 'poor_visibility'];        // 種の行ごとの項目（個体数など）を持たない固定項目（サーバーの fields.NO_SPECIES_FIELDS と同じ）
function defaultSpFields() {
  const out = {};
  (S.fields.fields || []).filter(f => f.scope === 'species' && !f.repeat && f.default).forEach(f => { out[f.key] = [f.default]; });
  return out;
}
/* 確定するときに送る、種 code の項目の値 = 判定の欄に出ている値。まだ値のない項目（自動判定をそのまま確定するとき、など）は、欄に出ている既定値（個体数なら 1）を入れる。
   以前は、欄には 1 が出ているのに保存されず、CSV の count が空になっていた（種を付け直すと保存されていた）。人が消した値（空にした欄）は、空のまま。「動物なし」「有効範囲」には、項目の値はない */
function spFieldsForSave(code) {
  if (SP_NO_FIELDS.includes(code)) return {};
  const store = Object.assign({}, S.spFields[code] || {}), d = defaultSpFields();
  Object.keys(d).forEach(k => { if (store[k] === undefined) store[k] = d[k]; });
  return cleanFields(store);
}

// ---- 追加項目 ----
function fieldInput(f, value, onchange, idAttr) {
  const v = value ?? '';
  const common = `${idAttr || ''}`;
  if (f.type === 'select') return `<select ${common}><option value=""></option>${f.options.map(o => `<option value="${esc(o)}" ${o === v ? 'selected' : ''}>${esc(o)}</option>`).join('')}</select>`;
  if (f.type === 'multiselect') { const set = new Set(String(v).split(';').filter(Boolean)); return `<span class="ms" ${common}>${f.options.map(o => `<label><input type="checkbox" value="${esc(o)}" ${set.has(o) ? 'checked' : ''}>${esc(o)}</label>`).join('')}</span>`; }
  if (f.type === 'check') return `<input type="checkbox" ${common} ${v === '1' || v === 'true' ? 'checked' : ''}>`;
  if (f.type === 'number') return `<input type="number" step="any" ${common} value="${esc(v)}">`;
  if (f.type === 'time') return `<span style="display:flex;gap:4px"><input type="number" step="0.01" min="0" ${common} value="${esc(v)}"><button class="small now" type="button" title="${esc(t('now_time'))}">⏱</button></span>`;
  return `<input type="text" ${common} value="${esc(v)}" spellcheck="false">`;
}
function readInput(f, el) {
  if (!el) return '';
  if (f.type === 'multiselect') return [...el.querySelectorAll('input:checked')].map(i => i.value).join(';');
  if (f.type === 'check') return el.checked ? '1' : '';
  return el.value;
}
function bindField(container, f, get, set) {
  const el = container.querySelector(`[data-f="${f.key}"]`);
  if (!el) return;
  const ev = (f.type === 'text' || f.type === 'number' || f.type === 'time') ? 'input' : 'change';
  if (f.type === 'multiselect') el.querySelectorAll('input').forEach(i => i.addEventListener('change', () => { set(readInput(f, el)); S.dirty = true; }));
  else el.addEventListener(ev, () => { set(readInput(f, el)); S.dirty = true; });
  const now = el.parentElement && el.parentElement.querySelector('button.now');
  if (now) now.onclick = () => { const s = currentTimeSec(); if (s != null) { el.value = s.toFixed(2); set(el.value); S.dirty = true; } };
}
function groupsOf(fields) {   // ＋の項目を「組」ごとにまとめる（組がなければ項目ごと）
  const groups = [];
  fields.filter(f => f.repeat).forEach(f => { const g = f.group || f.key; let gr = groups.find(x => x.name === g); if (!gr) { gr = { name: g, fields: [] }; groups.push(gr); } gr.fields.push(f); });
  return groups;
}
function renderRepeat(store, group) {
  const n = Math.max(0, ...group.fields.map(f => (store[f.key] || []).length));
  const rows = [];
  for (let i = 0; i < n; i++) rows.push(`<tr data-i="${i}">${group.fields.map(f => `<td>${fieldInput(f, (store[f.key] || [])[i], null, `data-f="${f.key}" data-i="${i}"`)}</td>`).join('')}<td class="x"><button type="button" class="del" title="×">×</button></td></tr>`);
  const head = group.fields.map(f => `<th>${esc(fdLabel(f))}</th>`).join('') + '<th></th>';
  return `<div class="rep-head"><span>${esc(fdLabel(group.fields[0]))}</span><button type="button" class="small add">${esc(t('add_record'))}</button><button type="button" class="fdel" data-fdel="${esc(group.fields.map(f => f.key).join(','))}" title="${esc(t('fd_remove_tip'))}">−</button></div>
    <table class="rep"><thead><tr>${head}</tr></thead><tbody>${rows.join('')}</tbody></table>`;
}
/* 右の欄の「−」: 項目（か ＋ の組、か「対象ごとの項目」の箱の中身全部）をプロジェクトの追加項目から外す。入力済みの値は残るが表には出なくなる */
async function removeFields(keys) {
  const fields = S.fields.fields || [];
  const names = keys.map(k => { const f = fields.find(x => x.key === k); return f ? fdLabel(f) : k; });
  if (!await confirmModal(t('fd_remove_title'), `<div>${esc(names.join(', '))}</div><div class="note">${esc(t('fd_remove_q'))}</div>`, t('fd_remove_ok'), true)) return;
  try {
    S.fields = await api('/api/fields', { fields: fields.filter(f => !keys.includes(f.key)).map((f, i) => Object.assign({}, f, { order: i })) });
    if (S.cur) renderFieldsPanel();
    toast(`${t('fd_removed')}: ${names.join(', ')}`);
  } catch (e) { toast(e.message, 'error'); }
}
const fdelBtn = keys => `<button type="button" class="fdel" data-fdel="${esc(keys.join(','))}" title="${esc(t('fd_remove_tip'))}">−</button>`;
function bindRepeat(container, store, group, rerender) {
  container.querySelector('button.add').onclick = () => {
    group.fields.forEach(f => { store[f.key] = store[f.key] || []; });
    const n = Math.max(0, ...group.fields.map(f => store[f.key].length));
    group.fields.forEach(f => { while (store[f.key].length < n) store[f.key].push(''); store[f.key].push(f.default || ''); });
    S.dirty = true; rerender();
    const last = container.querySelector('tbody tr:last-child input, tbody tr:last-child select'); if (last) last.focus();
  };
  container.querySelectorAll('tbody tr').forEach(tr => {
    const i = parseInt(tr.dataset.i);
    group.fields.forEach(f => {
      const el = tr.querySelector(`[data-f="${f.key}"]`);
      if (!el) return;
      const ev = (f.type === 'text' || f.type === 'number' || f.type === 'time') ? 'input' : 'change';
      const set = () => { store[f.key] = store[f.key] || []; while (store[f.key].length <= i) store[f.key].push(''); store[f.key][i] = readInput(f, el); S.dirty = true; };
      if (f.type === 'multiselect') el.querySelectorAll('input').forEach(x => x.addEventListener('change', set)); else el.addEventListener(ev, set);
      const now = el.parentElement && el.parentElement.querySelector('button.now');
      if (now) now.onclick = () => { const s = currentTimeSec(); if (s != null) { el.value = s.toFixed(2); set(); } };
    });
    tr.querySelector('button.del').onclick = () => { group.fields.forEach(f => { if (store[f.key]) store[f.key].splice(i, 1); }); S.dirty = true; rerender(); };
  });
}
function renderFieldsPanel() {
  const fields = S.fields.fields || [];
  const spF = fields.filter(f => f.scope === 'species'), itF = fields.filter(f => f.scope === 'item');
  // 種の行ごと
  const host = $('#spFields');
  host.innerHTML = '';
  const addBtn = scope => `<button type="button" class="small right addf" data-scope="${scope}" title="${esc(t('fd_add_tip'))}">${esc(t('fd_add_short'))}</button>`;
  S.sel.filter(c => !SP_NO_FIELDS.includes(c)).forEach(code => {
    const store = S.spFields[code] = S.spFields[code] || {};
    const div = document.createElement('div'); div.className = 'box spf';
    const simple = spF.filter(f => !f.repeat);
    div.innerHTML = `<div class="box-head">${esc(spLabel(code))}${addBtn('species')}</div>` +
      simple.map(f => `<div class="fld" title="${esc(f.help || '')}"><span>${esc(fdLabel(f))}</span>${fieldInput(f, (store[f.key] || [])[0] ?? f.default, null, `data-f="${f.key}"`)}${fdelBtn([f.key])}</div>`).join('') +
      groupsOf(spF).map(g => `<div class="repwrap" data-g="${esc(g.name)}">${renderRepeat(store, g)}</div>`).join('');
    simple.forEach(f => bindField(div, f, () => (store[f.key] || [])[0], v => { store[f.key] = [v]; }));
    groupsOf(spF).forEach(g => bindRepeat(div.querySelector(`.repwrap[data-g="${g.name}"]`), store, g, renderFieldsPanel));
    host.appendChild(div);
  });
  // 対象ごと（項目がなくても「＋ 項目」のために箱は出す。箱の「−」で項目を全部外す。項目がないときの「−」は箱を隠す（設定 → 追加項目 で対象ごとの項目を足せばまた出る））
  const ib = $('#itemFields');
  let hideBox = false; try { hideBox = localStorage.getItem('tn_hide_item_fields') === '1'; } catch (e) { /* */ }
  ib.classList.toggle('hidden', hideBox && !itF.length);
  const simple = itF.filter(f => !f.repeat);
  ib.innerHTML = `<div class="box-head">${esc(t('fields_item'))}${addBtn('item')}<button type="button" class="fdel" data-fdel-box="1" title="${esc(itF.length ? t('fd_remove_box_tip') : t('fd_hide_box_tip'))}">−</button></div>` +
    simple.map(f => `<div class="fld" title="${esc(f.help || '')}"><span>${esc(fdLabel(f))}</span>${fieldInput(f, (S.itemFields[f.key] || [])[0] ?? f.default, null, `data-f="${f.key}"`)}${fdelBtn([f.key])}</div>`).join('') +
    groupsOf(itF).map(g => `<div class="repwrap" data-g="${esc(g.name)}">${renderRepeat(S.itemFields, g)}</div>`).join('');
  simple.forEach(f => bindField(ib, f, () => (S.itemFields[f.key] || [])[0], v => { S.itemFields[f.key] = [v]; }));
  groupsOf(itF).forEach(g => bindRepeat(ib.querySelector(`.repwrap[data-g="${g.name}"]`), S.itemFields, g, renderFieldsPanel));
  document.querySelectorAll('#spFields button.addf, #itemFields button.addf').forEach(b => { b.onclick = () => addFieldDialog(b.dataset.scope); });
  document.querySelectorAll('#spFields button[data-fdel], #itemFields button[data-fdel]').forEach(b => { b.onclick = () => removeFields(b.dataset.fdel.split(',')); });
  const bx = ib.querySelector('button[data-fdel-box]');
  if (bx) bx.onclick = () => {
    if (itF.length) removeFields(itF.map(f => f.key));
    else { try { localStorage.setItem('tn_hide_item_fields', '1'); } catch (e) { /* */ } ib.classList.add('hidden'); toast(t('fd_box_hidden')); }
  };
}
function renderJudgeInfo(d) {
  const el = $('#judgeInfo');
  const parts = [`${t('st_' + d.status)}`];
  if (d.verified_by) parts.push(`${d.verified_by} · ${(d.verified_at || '').replace('T', ' ').slice(0, 16)}`);
  if (d.assignee) parts.push(`${t('assign')}: ${d.assignee}`);
  el.textContent = parts.join(' · ');
}

// ---- 保存 ----
function cleanFields(store) {
  const out = {};
  Object.entries(store || {}).forEach(([k, vals]) => { const arr = (Array.isArray(vals) ? vals : [vals]).map(v => v == null ? '' : String(v)); if (arr.some(v => v !== '')) out[k] = arr; });
  return out;
}
/* opts.noAdvance: 確定だけをして、次へは進まない（滞在時間の入力に入るとき。ボタンから呼ばれたときの引数は Event なので、真かどうかを厳密に見る） */
async function confirmAndNext(opts) {
  if (!S.cur || S.busy) return;
  if (!S.cur.kind) return;                               // 次の対象を読み込んでいる途中（S.cur は番号だけで、種の欄はまだ前の対象のもの）。ここで確定すると、前の種が、まだ見ていない対象に付いてしまう
  if (!S.sel.length) { toast(t('need_species'), 'error'); return; }
  if (S.picked.size) return confirmSelection();          // 選択中: 同じ判定を選択した全部に付ける
  // 「滞在時間」を出している間に動物を選んだ動画では、キーの Enter は、ここへ来る前に stay.js の stayKey が取る（侵入 → 退出 → 侵入回数 → 次の動画）。
  // その最後と、「確定して次へ」のボタンが、ここへ来る
  const advance = !(opts && opts.noAdvance === true) && S.settings.auto_advance !== false;
  S.busy = true;
  try {
    const spf = {}; S.sel.forEach(c => { spf[c] = spFieldsForSave(c); });
    const body = { species: S.sel, fields: cleanFields(S.itemFields), species_fields: spf, note: $('#noteInput').value };
    if (CROPS.data && CROPS.id === S.cur.id && CROPS.sel != null) body.anchor_k = CROPS.sel;      // 確定したときに選んでいた枠 = この動画の学習フレーム
    const res = await api(`/api/items/${S.cur.id}/save`, body);
    if (res.anchors && CROPS.id === S.cur.id) setAnchors(res.anchors);
    S.cur.status = 'verified'; S.cur.verified_by = res.state.verified_by; S.cur.verified_at = res.state.verified_at; S.cur.judgements = res.state.judgements;
    patchRow({ id: S.cur.id, status: 'verified', judgements: res.state.judgements, note: res.state.note, agree: res.agree == null ? null : res.agree });
    if (S.cur) { S.cur.agree = res.agree; S.cur.status = 'verified'; S.cur.judgements = res.state.judgements; S.cur.verified_by = S.settings.user_name || ''; renderJudgeBoxes(S.cur); }
    renderJudgeInfo(S.cur); renderJudgeBoxes(S.cur);
    toast(t('saved'));
    S.busy = false;
    S.dirty = false;                                       // 保存した。このあと変えるまで、未保存のものはない
    if (S.facets && S.facets.counts) refreshFacets();
    if (advance) await advanceAfterConfirm();
  } catch (e) { S.busy = false; toast(e.message, 'error'); }
}
/* 確定したあと、次の対象へ進む */
async function advanceAfterConfirm() {
  // 絞り込みが「未処理」などで、確定した対象が一覧から外れるときは、位置が 1 つずれるので同じ位置を開く
  const dropsOut = (S.filter.status === 'new' || S.filter.status === 'auto' || S.filter.status === 'unverified');
  if (dropsOut) { const idx = S.curIndex; await reloadList(true); const r = await rowAtAsync(Math.min(idx, S.total - 1)); if (r && r.id !== S.cur.id) openItem(r.id, Math.min(idx, S.total - 1)); else if (!r) toast(t('last_item')); }
  else goStep(1);
}
/* 選択した全部に、いまの判定（種・項目・メモ）を付けて確認済みにする */
async function confirmSelection() {
  const ids = selectionIds();
  if (!await confirmModal(t('sel_judge_title'), `<div>${ids.length} ${t('items')}: ${esc(S.sel.map(c => spLabel(c)).join(', '))}</div><div class="note">${esc(t('sel_judge_help'))}</div>`, t('confirm'))) return;
  S.busy = true;
  try {
    const spf = {}; S.sel.forEach(c => { spf[c] = spFieldsForSave(c); });
    const r = await api('/api/items/bulk', { ids, action: 'judge', payload: { species: S.sel, fields: cleanFields(S.itemFields), species_fields: spf, note: $('#noteInput').value } });
    toast(`${r.n} ${t('sel_judged')}`);
    S.busy = false;
    clearSelection(false);
    await refreshFacets(); await reloadList(true);
    if (S.cur) refreshCurrent();
  } catch (e) { S.busy = false; toast(e.message, 'error'); }
}
async function clearJudgement() {
  if (!S.cur || S.busy || !S.cur.kind) return;          // 読み込んでいる途中の対象には、何もしない
  if (S.picked.size) {
    const ids = selectionIds();
    if (!await confirmModal(t('clear_judgement'), `<div>${ids.length} ${t('items')}</div>`, t('clear_judgement'), true)) return;
    try { const r = await api('/api/items/bulk', { ids, action: 'clear' }); toast(`${r.n} ${t('cleared')}`); clearSelection(false); await refreshFacets(); await reloadList(true); if (S.cur) refreshCurrent(); } catch (e) { toast(e.message, 'error'); }
    return;
  }
  try {
    const res = await api(`/api/items/${S.cur.id}/save`, { species: [], status: 'new', note: $('#noteInput').value });
    S.cur.status = 'new'; S.cur.judgements = []; S.cur.verified_by = null;
    patchRow({ id: S.cur.id, status: 'new', judgements: [] });
    loadJudgement(Object.assign(S.cur, res.state, { judgements: [] }));
    refreshFacets(); toast(t('cleared'));
  } catch (e) { toast(e.message, 'error'); }
}
async function undoLast() {
  try {
    const res = await api('/api/undo', {});
    toast(t('undone'));
    await reloadList(true); refreshFacets();
    if (S.cur && S.cur.id === res.item_id) openItem(res.item_id, S.curIndex); else openItem(res.item_id);
  } catch (e) { toast(e.message, 'error'); }
}
/* 1 つ前の動画・画像の記録を、いまの対象の欄に写す（Timelapse の「前の値をコピー」と同じ使い方。確認事項 185 回目）。
   写すのは、種と、種ごとの項目（個体数など）と、対象ごとの項目。秒を入れる項目（行動の開始・終了）、メモ、滞在時間は、その動画のものなので写さない。
   「前」は、一覧でいま開いている対象の 1 つ上（絞り込みと並べ方のとおり）。人が付けた記録（確認済み、または CSV・手で付けたもの）だけを写す。AI の判定のままのものは写さない。
   写しただけでは保存しない: 見て確かめてから、Enter か → で確定する */
async function copyPrevious() {
  if (!S.cur || S.busy || !S.cur.kind) return;
  const id = S.cur.id;
  try {
    let prev = S.curIndex > 0 ? await rowAtAsync(S.curIndex - 1) : null;
    if (!prev && S.curIndex < 0) { const d = await api(`/api/items/${id}/neighbor?${listQuery({ step: -1 })}`).catch(() => null); prev = d && d.item; }
    if (!prev) { toast(t('cp_first')); return; }
    const d = await api(`/api/items/${prev.id}`);
    if (!S.cur || S.cur.id !== id) return;                 // 読んでいる間に、ほかの対象へ移った
    const js = humanJudgements(d);
    if (!js.length) { toast(t('cp_none')); return; }
    const timeKeys = new Set(((S.fields && S.fields.fields) || []).filter(f => f.type === 'time').map(f => f.key));
    const keep = o => { const out = {}; Object.entries(o || {}).forEach(([k, v]) => { if (!timeKeys.has(k)) out[k] = JSON.parse(JSON.stringify(v)); }); return out; };
    S.sel = js.map(j => j.species);
    S.spFields = {};
    js.forEach(j => { S.spFields[j.species] = keep(j.fields); });
    S.itemFields = keep(d.fields);
    S.dirty = true;
    renderSpeciesPanel(); renderFieldsPanel();
    if (typeof staySpeciesChanged === 'function') staySpeciesChanged();
    toast(`${t('cp_done')}: ${S.sel.map(c => spLabel(c)).join(', ')}`);
  } catch (e) { toast(e.message, 'error'); }
}
// → キー: 種にチェックがあって未保存なら確定してから次へ、なければそのまま次へ（← は前へ）
async function confirmOrStep(step) {
  if (!S.cur || S.busy) return;
  if (S.dirty && S.sel.length && S.cur.kind) {          // 読み込んでいる途中の対象は、確定せずに移る
    const adv = S.settings.auto_advance;
    S.settings.auto_advance = false;
    try { await confirmAndNext(); } finally { S.settings.auto_advance = adv; }
    if (S.cur.status !== 'verified') return;      // 保存に失敗したら動かない
  }
  goStep(step);
}

// 種の登録の窓は species.js（speciesRegisterDialog。確認事項 149 回目）

function wireJudge() {
  $('#btnConfirm').onclick = confirmAndNext;
  $('#btnAddSpecies').onclick = () => S.project && speciesRegisterDialog({ selectAfter: true });      // 登録のしかたを選ぶ（1 種ずつ / CSV から / 候補から）
  $('#btnFav').onclick = toggleFavorite;
  $('#btnTime').onclick = () => S.cur && timeDialog();
  $('#btnClear').onclick = clearJudgement;
  $('#btnCopyPrev').onclick = copyPrevious;
  $('#btnUndo').onclick = undoLast;
  $('#btnOtherSpecies').onclick = () => otherSpeciesDialog();
  $('#btnSpKeys').onclick = () => S.project && speciesKeysDialog();      // 種を選ぶショートカットキーを決める（species.js。確認事項 154 回目）
  let noteTimer = null;
  $('#noteInput').addEventListener('input', () => { S.dirty = true; clearTimeout(noteTimer); noteTimer = setTimeout(() => { if (S.cur) api(`/api/items/${S.cur.id}/note`, { note: $('#noteInput').value }).then(() => patchRow({ id: S.cur.id, note: $('#noteInput').value })).catch(() => {}); }, 600); });
}


// ---- 学習に使う枠（右の欄）: 自動判定で分類器に入れた枠を並べる。クリックで選んでそのフレームへ、✕ で学習から外す ----
const CROPS = { id: null, data: null, sel: null, loading: false, anchors: {}, anchorAuto: true };
async function loadCrops(d) {
  CROPS.id = d ? d.id : null; CROPS.data = null; CROPS.sel = null; CROPS.anchors = {}; CROPS.anchorAuto = true; CROPS.loading = true;
  try { await loadCropsInner(d); }
  finally {
    if (!d || CROPS.id === d.id) {
      CROPS.loading = false;
      if (typeof applyBoxMode === 'function') applyBoxMode();        // 枠の表示が「学習に使う枠」なら、どの枠かが分かった時点で描き直す
      if (typeof applyOpenMode === 'function') applyOpenMode();      // 開いたとき「学習枠で止める」なら、ここで枠のフレームへ
    }
  }
}
async function loadCropsInner(d) {
  const box = $('#cropsBox'), grid = $('#cropsGrid'), none = $('#cropsNone');
  if (!d || d.kind !== 'video' && d.kind !== 'image' || !d.det_state) { box.classList.add('hidden'); grid.innerHTML = ''; return; }
  let r;
  try { r = await api(`/api/items/${d.id}/crops`); } catch (e) { box.classList.add('hidden'); return; }
  if (!S.cur || S.cur.id !== d.id) return;
  const det = $('#cropsDet');
  if (!r.has_features || !r.crops.length) {                          // 枠の記録がない（判定していない・特徴量を保存しない設定・方式 B の古い版で判定した）
    box.classList.remove('hidden'); grid.innerHTML = '';
    $('#cropsCount').textContent = '0';
    const noAnimal = !!(d.det && d.det_state === 1 && !d.det.animal);           // 検出済みで動物の枠がない（動物なし・人だけ・検出器が見落とした）
    none.classList.remove('hidden'); none.textContent = t(r.has_features || noAnimal ? 'crops_zero' : 'crops_none');
    det.ontoggle = null;
    return;
  }
  none.classList.add('hidden');
  CROPS.data = r; CROPS.anchors = r.anchors || {}; CROPS.anchorAuto = r.anchor_auto !== false;
  const c0 = cropDefault();
  CROPS.sel = c0 ? c0.k : null;
  box.classList.remove('hidden');
  try { det.open = localStorage.getItem('tn_crops_open') === '1'; } catch (e) { /* */ }
  det.ontoggle = () => { try { localStorage.setItem('tn_crops_open', det.open ? '1' : '0'); } catch (e) { /* */ } if (det.open) renderCrops(); };
  renderCrops();
}
/* 開いた直後に選ぶ枠 = この動画の学習フレーム（人が確定したときに選んだ枠。なければ信頼度が最も高い・静止でない・外していない枠 = サーバーの既定）。
   種が複数なら最初の種の枠。記録がなければ信頼度順の先頭 */
function cropDefault() {
  const r = CROPS.data; if (!r || !r.crops.length) return null;
  const sps = Object.keys(CROPS.anchors || {}).sort();
  for (const sp of sps) { const c = r.crops.find(x => x.k === CROPS.anchors[sp]); if (c) return c; }
  const byC = r.crops.slice().sort((a, b) => b.conf - a.conf || a.k - b.k);
  return byC.find(c => !c.excluded && !c.static) || byC.find(c => !c.excluded) || byC[0];
}
/* 確定したあと: サーバーが記録した学習フレーム（種 → 枠）を欄に反映 */
function setAnchors(anchors) {
  CROPS.anchors = anchors || {}; CROPS.anchorAuto = !Object.keys(CROPS.anchors).length;
  if (CROPS.data) { const byK = {}; Object.entries(CROPS.anchors).forEach(([sp, k]) => { byK[k] = sp; }); CROPS.data.crops.forEach(c => { c.anchor = byK[c.k] || null; }); }
  renderCrops();
  if (typeof applyBoxMode === 'function') applyBoxMode();
}
function cropSelected() { const r = CROPS.data; return r ? (r.crops.find(c => c.k === CROPS.sel) || null) : null; }
/* 枠を選ぶ（右の欄で枠が光る。seek なら動画をそのフレームで止める）。枠の表示が「学習に使う枠」なら動画の上でも太く */
function selectCrop(k, seek) {
  const c = CROPS.data && CROPS.data.crops.find(x => x.k === k); if (!c) return;
  CROPS.sel = k;
  $('#cropsGrid').querySelectorAll('.crop').forEach(f => f.classList.toggle('sel', parseInt(f.dataset.k, 10) === k));
  if (seek && S.cur && S.cur.kind === 'video' && typeof seekTo === 'function') { const v = player(); if (!v.classList.contains('hidden') && v.src) { v.pause(); seekTo(c.t); } }
  if (typeof applyBoxMode === 'function') applyBoxMode();
}
/* ↑ ↓ キー: 時刻順で前・次の枠へ（外した枠は飛ばす。全部外していれば全部の中で） */
function cropStep(dir) {
  const r = CROPS.data; if (!r || !r.crops.length) return false;
  let list = r.crops.filter(c => !c.excluded).sort((a, b) => a.t - b.t || a.k - b.k);
  if (!list.length) list = r.crops.slice().sort((a, b) => a.t - b.t || a.k - b.k);
  let i = list.findIndex(c => c.k === CROPS.sel);
  if (i < 0) i = dir > 0 ? -1 : list.length;
  i = Math.max(0, Math.min(list.length - 1, i + dir));
  selectCrop(list[i].k, true);
  return true;
}
function renderCrops() {
  const r = CROPS.data, grid = $('#cropsGrid'), det = $('#cropsDet');
  if (!r) return;
  const nOff = r.crops.filter(c => c.excluded).length, nStatic = r.crops.filter(c => c.static && !c.excluded).length;
  $('#cropsCount').textContent = `${r.crops.length}${nOff ? ` · ${t('crops_excluded')} ${nOff}` : ''}${nStatic ? ` · ${t('crops_static')} ${nStatic}` : ''}`;
  if (!det.open) { grid.innerHTML = ''; return; }
  const multi = Object.keys(CROPS.anchors || {}).length > 1;
  grid.innerHTML = r.crops.map(c => `<figure class="crop ${c.excluded ? 'off' : ''} ${c.static && !c.excluded ? 'static' : ''} ${c.k === CROPS.sel ? 'sel' : ''} ${c.anchor ? 'anchor' : ''}" data-k="${c.k}" title="${esc(`${c.t.toFixed(1)} s · conf ${c.conf.toFixed(2)}${c.code ? ` · ${spLabel(c.code)} ${(c.p * 100).toFixed(0)}%` : ''}${c.static ? ` · ${t(r.static_applies ? 'crops_static_tip' : 'crops_static_tip_off')}` : ''}${c.anchor ? ` · ${t('crops_anchor')}${CROPS.anchorAuto ? t('crops_anchor_auto') : ''}${multi ? ` (${spLabel(c.anchor)})` : ''}` : ''} · ${t('crop_click_tip')}`)}">
      <img src="/api/items/${r.id}/crop/${c.k}" loading="lazy" alt="">${c.anchor ? `<span class="anchor-tag">${esc(t('crops_anchor'))}${CROPS.anchorAuto ? esc(t('crops_anchor_auto')) : ''}${multi ? ` ${esc(spLabel(c.anchor))}` : ''}</span>` : ''}<button type="button" class="crop-x" title="${esc(t(c.excluded ? 'crop_restore_tip' : 'crop_x_tip'))}">${c.excluded ? '↺' : '✕'}</button><figcaption>${c.t.toFixed(1)}s · ${c.conf.toFixed(2)}${c.code ? ` · ${esc(spLabel(c.code))}` : ''}${c.static && !c.excluded ? ` · <span class="static-tag">${esc(t('crops_static'))}</span>` : ''}</figcaption></figure>`).join('');
  grid.querySelectorAll('.crop').forEach(f => {
    f.onclick = () => selectCrop(parseInt(f.dataset.k, 10), true);
    f.querySelector('.crop-x').onclick = e => { e.preventDefault(); e.stopPropagation(); toggleCrop(parseInt(f.dataset.k, 10)); };
  });
}
async function setCrops(ks, excluded) {
  const r = CROPS.data; if (!r || !ks.length) return;
  try {
    const res = await api(`/api/items/${r.id}/crops/exclude`, { ks, excluded });
    if (CROPS.data !== r) return;
    const ex = new Set(res.excluded);
    r.crops.forEach(c => { c.excluded = ex.has(c.k); });
    r.excluded = res.excluded;
    renderCrops();
    if (typeof applyBoxMode === 'function') applyBoxMode();
  } catch (e) { toast(e.message, 'error'); }
}
function toggleCrop(k) { const c = CROPS.data && CROPS.data.crops.find(x => x.k === k); if (c) setCrops([k], !c.excluded); }
function wireCrops() {
  $('#cropsAllOff').onclick = e => { e.preventDefault(); e.stopPropagation(); if (CROPS.data) setCrops(CROPS.data.crops.map(c => c.k), true); };
  $('#cropsAllOn').onclick = e => { e.preventDefault(); e.stopPropagation(); if (CROPS.data) setCrops(CROPS.data.crops.map(c => c.k), false); };
}
