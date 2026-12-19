'use strict';
/* 再生（video 要素）。AVI などはサーバーが再生用 MP4 を作るので、できるまで待つ。速さ 0.5 / 1 / 2 / 4、コマ送り、ループ */

const P = { fps: 25, duration: 0, pollTimer: null, seeking: false, boxes: [], boxTimes: [], boxItem: null, raf: null, barRaf: null, ready: null, openDone: null };

/* いま使っている再生器: <video>（MP4 など）か、MJPEG の AVI をそのまま描く AviPlayer（avi.js。<video> と同じ顔） */
function player() { return (P.avi && P.avi.active) ? P.avi : $('#player'); }

function stopMedia() {
  clearTimeout(P.pollTimer); P.pollTimer = null;
  const v = $('#player');
  v.pause(); v.removeAttribute('src'); v.load();
  if (P.avi) P.avi.close();
  $('#photo').classList.add('hidden'); $('#photo').removeAttribute('src');
  v.classList.add('hidden');
  renderVideoBar();
}

async function showMedia(d, token) {
  const v = $('#player'), img = $('#photo');
  clearTimeout(P.pollTimer); P.pollTimer = null;
  v.pause();
  if (P.avi) P.avi.close();
  if (!d.exists) { stopMedia(); showOverlay(t('file_missing'), d.abs_path); return; }
  if (d.kind === 'image') {
    v.classList.add('hidden'); v.removeAttribute('src'); v.load();
    img.classList.remove('hidden'); img.src = `/api/items/${d.id}/image`;
    img.onload = () => { if (token === S.playToken) hideOverlay(); };
    img.onerror = () => { if (token === S.playToken) showOverlay(t('file_missing')); };
    P.fps = 0; P.duration = 0; renderVideoBar();
    return;
  }
  img.classList.add('hidden'); img.removeAttribute('src');
  P.fps = d.fps || 25; P.duration = d.duration || 0;
  const nextIds = await neighborIds(S.settings.prefetch_n ?? 3);
  if (token !== S.playToken) return;
  let res;
  try { res = await api(`/api/items/${d.id}/prepare`, { next_ids: nextIds }); } catch (e) { showOverlay(e.message); return; }
  if (token !== S.playToken) return;
  if (res.mjpeg && P.avi) {                       // MJPEG の AVI: 変換せずにそのまま
    v.classList.add('hidden'); v.removeAttribute('src'); v.load();
    const ok = await playAvi(d, token, res.next_mjpeg || []);
    if (ok || token !== S.playToken) return;
    try { res = await api(`/api/items/${d.id}/prepare`, { next_ids: nextIds, no_mjpeg: true }); } catch (e) { showOverlay(e.message); return; }   // 読めなければ従来の変換
    if (token !== S.playToken) return;
  }
  v.classList.remove('hidden');
  if (res.ready) { playSrc(d.id, token); return; }
  showOverlay(t('transcoding'), t('transcoding_sub'));
  const poll = async () => {
    if (token !== S.playToken) return;
    let r;
    try { r = await api(`/api/items/${d.id}/prepare`, { no_mjpeg: true }); } catch (e) { showOverlay(e.message); return; }
    if (token !== S.playToken) return;
    if (r.ready) playSrc(d.id, token);
    else if (r.transcoding) P.pollTimer = setTimeout(poll, 1000);
    else showOverlay(t('no_ffmpeg'));
  };
  P.pollTimer = setTimeout(poll, 1000);
}

/* MJPEG の AVI の先読み: いま見ている動画を読み終えたら、次の動画（prepare が返す next_mjpeg）のファイルを裏で読んでおく（画面側のメモリに。合計の上限あり）。
   次へ進んだときは読んであるものをそのまま使うので待たない。読み込み中でも、届いたコマから表示・再生する（AviPlayer.open） */
const AVI_PRE_MAX_BYTES = 600e6;
P.aviPre = new Map();          // item id → AviFetch
function aviPrefetch(ids, keepId) {
  if (typeof AviFetch !== 'function') return;
  const want = new Set(ids);
  for (const [id, fx] of P.aviPre) if (!want.has(id) && id !== keepId) { if (!fx.done) fx.abort(); P.aviPre.delete(id); }
  let bytes = 0;
  for (const fx of P.aviPre.values()) bytes += fx.total || fx.loaded;
  for (const id of ids) {
    if (P.aviPre.has(id) || bytes > AVI_PRE_MAX_BYTES) continue;
    const fx = new AviFetch(`/api/items/${id}/raw`);
    fx.promise.catch(() => { if (P.aviPre.get(id) === fx) P.aviPre.delete(id); });
    P.aviPre.set(id, fx);
    bytes += 150e6;            // 大きさが分かるまでの見込み
  }
}
async function playAvi(d, token, nextMjpeg) {
  const a = P.avi;
  showOverlayLater(t('loading'), '', 300);
  const pre = P.aviPre.get(d.id);
  if (pre) P.aviPre.delete(d.id);
  try {
    const info = await a.open(`/api/items/${d.id}/raw`, () => token === S.playToken,
      (n, total) => { if (token === S.playToken) showOverlay(t('loading'), `${(n / 1e6).toFixed(0)}${total ? ' / ' + (total / 1e6).toFixed(0) : ''} MB`); }, pre && !pre.aborted ? pre : undefined);
    if (token !== S.playToken) return true;
    P.fps = info.fps || P.fps; P.duration = a.duration || P.duration;
    a.playbackRate = S.settings.play_speed || 1; a.loop = !!$('#vbLoop').checked;
    hideOverlay(); renderVideoBar(); drawBoxes();
    mediaReady(d.id, token);
    const fx = a._fetch;
    const startPre = () => { if (token === S.playToken) aviPrefetch((nextMjpeg || []).slice(0, Math.max(1, Math.min(3, S.settings.prefetch_n ?? 3))), d.id); };
    if (fx && !fx.done) fx.promise.then(startPre, () => {}); else startPre();     // いまの動画を読み終えてから次を読む（読み出しを取り合わない）
    return true;
  } catch (e) {
    if (token !== S.playToken) return true;
    console.warn('AVI direct play failed, falling back to transcode:', e.message);
    a.close();
    return false;
  }
}

function playSrc(id, token) {
  const v = $('#player');
  showOverlayLater(t('loading'), '', 600);
  v.preload = 'auto';
  v.src = `/api/items/${id}/video`;
  // 再生速度: <video> は読み込み（load）のたびに playbackRate を defaultPlaybackRate に戻すので、両方に入れる（playbackRate だけだと、動画を開くたびに 1 倍に戻っていた）
  v.defaultPlaybackRate = S.settings.play_speed || 1;
  v.playbackRate = S.settings.play_speed || 1;
  v.loop = !!$('#vbLoop').checked;
  v.onloadedmetadata = () => { if (token !== S.playToken) return; v.playbackRate = S.settings.play_speed || 1; P.duration = v.duration || P.duration; hideOverlay(); renderVideoBar(); mediaReady(id, token); };
  v.onerror = () => { if (token !== S.playToken) return; showOverlay(t('cannot_play'), v.error ? v.error.message : ''); };
  v.load();
}

/* 再生バーの選択・チェックを設定（S.settings）に合わせる。起動時と、サーバーから設定を読み直したとき（setSnapshot）に呼ぶ。
   別の窓（同じサーバーをもう 1 つの窓で開いている）や API で設定が変わると、この窓の S.settings だけが差し替わって選択の表示と食い違っていた
   （「開いたら再生」と表示しているのに S.settings は crop → 学習フレームで止まる） */
function syncPlayerControls() {
  const s = S.settings || {};
  const bm = $('#vbBoxMode'), om = $('#vbOpenMode'), bx = $('#vbBoxes'), lp = $('#vbLoop'), en = $('#vbEnhance');
  if (!bm || !om) return;
  bm.value = s.box_mode || 'all';
  om.value = s.open_mode || 'play';
  if (bx) bx.checked = s.show_boxes !== false;
  if (lp) lp.checked = !!s.loop;
  if (en) { en.value = String(s.enhance || 0); applyEnhance(); }
}
/* 暗い動画の補正（設定 enhance 0〜4）: 画面側のガンマ補正（SVG の feComponentTransfer）。動画・AVI の描画・静止画に掛け、枠の重ね描きには掛けない。B キーで順に、- / + で 1 段ずつ */
function applyEnhance() {
  const en = $('#vbEnhance');
  const lv = Math.max(0, Math.min(4, parseInt((en && en.value) || S.settings.enhance || 0, 10) || 0));
  const w = $('#viewWrap');
  if (!w) return;
  w.classList.remove('fx1', 'fx2', 'fx3', 'fx4');
  if (lv) w.classList.add('fx' + lv);
}
function cycleEnhance() {
  const en = $('#vbEnhance'); if (!en) return;
  en.value = String((parseInt(en.value, 10) + 1) % 5);
  en.dispatchEvent(new Event('change'));
  toast(`${t('enhance_' + en.value)}`, 'info');
}
/* 補正を 1 段弱く（dir = -1）・強く（+1）。なし〜最強の端では止まる（- / + キー） */
function stepEnhance(dir) {
  const en = $('#vbEnhance'); if (!en) return;
  const v = Math.max(0, Math.min(4, (parseInt(en.value, 10) || 0) + dir));
  if (String(v) === en.value) return;
  en.value = String(v);
  en.dispatchEvent(new Event('change'));
  toast(`${t('enhance_' + en.value)}`, 'info');
}
/* 開いたとき（設定 open_mode）: play = 先頭から自動再生 / pause = 先頭のフレームで止める / crop = 学習に使う枠（右下の欄で選んだ枠。開いた直後は時刻のいちばん早い枠）のフレームで止める。
   学習に使う枠はまだ読んでいる途中かもしれないので、そのときは先頭で止めて待ち、読み終わったら loadCrops がもう一度 applyOpenMode() を呼ぶ */
function mediaReady(id, token) {
  if (token !== S.playToken) return;
  P.ready = id; P.openDone = null;
  applyOpenMode();
}
function applyOpenMode() {
  if (!S.cur || P.ready !== S.cur.id || P.openDone === S.cur.id) return;
  const v = player();
  if (v.classList.contains('hidden') || !v.src) return;
  const om = $('#vbOpenMode');
  const mode = (om && om.value) || (S.settings && S.settings.open_mode) || 'play';      // 画面に出ている選択が正（S.settings と食い違っていても見えている方に従う）
  if (mode === 'play') { P.openDone = S.cur.id; v.play().catch(() => {}); return; }
  v.pause();
  if (mode === 'pause') { P.openDone = S.cur.id; seekTo(0); return; }
  if (typeof CROPS === 'undefined' || CROPS.id !== S.cur.id || CROPS.loading) { seekTo(0); return; }      // 枠がまだ: 先頭で待つ
  P.openDone = S.cur.id;
  const c = (typeof cropSelected === 'function') ? cropSelected() : null;
  if (c) seekTo(c.t);
  else v.play().catch(() => {});          // 学習フレームがない（自動判定がまだ・動物の枠がない）: 止める所がないので先頭から再生
}
/* 秒 t のフレームへ（止めたまま）。AVI をそのまま読んでいる途中でそのコマがまだ届いていなければ、届いてから */
function seekTo(t) {
  const v = player();
  const a = (P.avi && v === P.avi) ? P.avi : null;
  if (a && a.loading && Math.round(t * a.fps) >= a.frames.length) {
    const idx = Math.round(t * a.fps), id = S.cur && S.cur.id;
    const later = () => {
      if (!S.cur || S.cur.id !== id || player() !== a) { a.removeEventListener('progress', later); a.removeEventListener('durationchange', later); return; }
      if (a.frames.length > idx || !a.loading) { a.removeEventListener('progress', later); a.removeEventListener('durationchange', later); a.seekFrame(Math.min(idx, a.frames.length - 1)); renderVideoBar(); }
    };
    a.addEventListener('progress', later); a.addEventListener('durationchange', later);
    return;
  }
  v.currentTime = t;
  renderVideoBar();
}

function renderVideoBar() {
  const v = player();
  const has = !v.classList.contains('hidden') && v.src;
  $('#vbPlay').textContent = (has && !v.paused) ? '❚❚' : '▶';
  $('#vbPlay').disabled = !has; $('#vbSlider').disabled = !has;
  ['vbHome', 'vbBack', 'vbFwd', 'vbBack10', 'vbFwd10'].forEach(id => { $('#' + id).disabled = !has; });
  if (has) renderBarPos(v);
  else { setText($('#vbInfo'), '0.00 / 0.00'); setText($('#vbPos'), ''); }
  document.querySelectorAll('button.spd').forEach(b => b.classList.toggle('active', parseFloat(b.dataset.v) === (S.settings.play_speed || 1)));
  $('#vbLoop').checked = !!S.settings.loop;
}

/* 進み具合の棒のつまみ・時刻・フレーム番号を、いまの再生位置にする。つまみを押している間（P.seeking）は、つまみには触らない（指の下から動かさない） */
function setText(el, s) { if (el.textContent !== s) el.textContent = s; }
function renderBarPos(v) {
  const cur = v.currentTime || 0, dur = v.duration || P.duration || 0, sl = $('#vbSlider');
  if (P.seeking && !sl.matches(':active')) P.seeking = false;      // 念のため: 離したことを取りこぼしても、押されていなければ、押している扱いをやめる（つまみが止まったままにならない）
  if (!P.seeking) { const pos = String(dur ? Math.round(1000 * cur / dur) : 0); if (sl.value !== pos) sl.value = pos; }
  setText($('#vbInfo'), `${fmtSec(cur)} / ${fmtSec(dur)}`);
  setText($('#vbPos'), P.fps ? `f${Math.round(cur * P.fps)}` : '');
}
/* 再生中は、画面の書き換えのたびに、つまみと時刻を進める。<video> の timeupdate は 1 秒に 4 回ほどしか来ないので、それだけだと、つまみが飛び飛びに動く */
function barLoop() {
  cancelAnimationFrame(P.barRaf); P.barRaf = null;
  const step = () => {
    const v = player();
    if (v.classList.contains('hidden') || !v.src || v.paused || v.ended) { P.barRaf = null; return; }
    renderBarPos(v);
    P.barRaf = requestAnimationFrame(step);
  };
  P.barRaf = requestAnimationFrame(step);
}

function togglePlay() {
  const v = player();
  if (v.classList.contains('hidden') || !v.src) return;
  if (v.paused) v.play().catch(() => {}); else v.pause();
  renderVideoBar();
}
function stepFrame(n) {
  const v = player();
  if (v.classList.contains('hidden') || !v.src) return;
  v.pause();
  const dt = 1 / (P.fps || 25);
  const dur = v.duration || P.duration || 0;
  v.currentTime = Math.max(0, Math.min(dur ? dur - dt / 2 : 1e9, v.currentTime + n * dt));
  renderVideoBar();
}
/* 先頭（Home）・最後（End）へ。再生中なら止める（コマを確かめる操作なので） */
function seekEdge(end) {
  const v = player();
  if (v.classList.contains('hidden') || !v.src) return;
  v.pause();
  const dur = v.duration || P.duration || 0, dt = 1 / (P.fps || 25);
  seekTo(end ? Math.max(0, dur - dt / 2) : 0);
}
function setSpeed(x) {
  S.settings.play_speed = x; player().playbackRate = x; renderVideoBar();
  const v = $('#player'); if (v) v.defaultPlaybackRate = x;       // 次に読み込む動画も、この速度で始まるように
  api('/api/settings', { play_speed: x }).catch(() => {});
}
function cycleSpeed(dir) {
  const sp = [0.5, 1, 2, 4]; let i = sp.indexOf(S.settings.play_speed || 1); i = Math.max(0, Math.min(sp.length - 1, i + dir)); setSpeed(sp[i]);
}
function currentTimeSec() { const v = player(); return (!v.classList.contains('hidden') && v.src) ? v.currentTime : null; }

// ---------- 検出枠（MegaDetector の枠を動画・画像に重ねる） ----------
const BOX_COLORS = { animal: '#3ddc84', person: '#ffb020', vehicle: '#4ea1ff' };
async function loadBoxes(d) {
  if (typeof BE !== 'undefined' && BE.on) boxEditEnd(false);
  P.boxes = []; P.boxTimes = []; P.boxesAll = []; P.boxItem = d.id;
  const wrap = $('#vbBoxesWrap');
  drawBoxes();
  if (!d.det || d.det_state !== 1) { wrap.classList.add('dim'); return; }
  wrap.classList.remove('dim');
  try {
    const r = await api(`/api/items/${d.id}/detections`);
    if (P.boxItem !== d.id) return;
    // 判定に使った閾値より弱い枠（0.1〜）は描かない（枠が見えるのに「動物なし」、を防ぐ）
    const ath = (d.det && d.det.animal_threshold) || (S.project && S.project.settings && S.project.settings.animal_threshold) || 0.2;
    const pth = (d.det && d.det.person_threshold) || (S.project && S.project.settings && S.project.settings.person_threshold) || 0.2;
    P.boxesAll = (r.boxes || []).filter(b => b.p >= (b.c === 'animal' ? ath : pth));
    applyBoxMode();
    drawBoxes();
  } catch (e) { /* */ }
}
function mediaRect() {   // 表示されているメディアの位置（object-fit: contain の中身）
  const v = player(), img = $('#photo');
  const el = !v.classList.contains('hidden') ? v : (!img.classList.contains('hidden') ? img : null);
  if (!el) return null;
  const nw = el.videoWidth || el.naturalWidth || 0, nh = el.videoHeight || el.naturalHeight || 0;
  const W = el.clientWidth, H = el.clientHeight;
  if (!nw || !nh || !W || !H) return null;
  const s = Math.min(W / nw, H / nh), w = nw * s, h = nh * s;
  return { x: el.offsetLeft + (W - w) / 2, y: el.offsetTop + (H - h) / 2, w, h };
}
/* 枠の表示の絞り方（設定 box_mode）: all = 判定の閾値以上の全部 / conf = 学習に使う信頼度（train_min_conf、既定 0.5）以上 / train = 学習に使う枠（右の欄「学習に使う枠」の 12 枚だけ。外したものは薄く）。
   train で枠の記録がない（まだ読んでいる途中・記録なし）ときは何も描かない（以前は 0.5 以上に落としていたので、多くのフレームに枠が出た） */
function applyBoxMode() {
  const all = P.boxesAll || [];
  const bm = $('#vbBoxMode');
  const mode = (bm && bm.value) || (S.settings && S.settings.box_mode) || 'all';       // 画面に出ている選択が正
  const minConf = (S.project && S.project.settings && S.project.settings.train_min_conf) || 0.5;
  let out = all;
  for (const b of all) { delete b.train; delete b.trainOff; delete b.trainSel; delete b.trainAnchor; }
  if (mode === 'conf') out = all.filter(b => b.c !== 'animal' || b.p >= minConf);
  else if (mode === 'train') {
    const crops = (typeof CROPS !== 'undefined' && CROPS.data && CROPS.id === P.boxItem && !CROPS.loading) ? CROPS.data.crops : [];
    out = [];
    for (const c of crops) {
      const bb = c.bbox || [];
      let best = null, bd = 1e9;
      for (const b of all) {
        if (b.c !== 'animal' || Math.abs(b.t - c.t) > 0.06) continue;
        const d = Math.abs(b.x - bb[0]) + Math.abs(b.y - bb[1]) + Math.abs(b.w - bb[2]) + Math.abs(b.h - bb[3]);
        if (d < bd) { bd = d; best = b; }
      }
      if (best && bd < 0.02) { best.train = c.k; best.trainOff = !!c.excluded; best.trainSel = (CROPS.sel === c.k); best.trainAnchor = !!c.anchor; if (!out.includes(best)) out.push(best); }
    }
  }
  P.boxes = out;
  P.boxTimes = [...new Set(P.boxes.map(b => b.t))].sort((a, b) => a - b);
  drawBoxes(); boxLoop();
}
function boxesNow() {
  if (!P.boxes.length) return [];
  const v = player();
  if (v.classList.contains('hidden') || !v.src) return P.boxes;        // 静止画: 全部
  const cur = v.currentTime || 0;
  let best = null;                                                      // いちばん近い抜き出し時刻（0.6 秒まで）
  for (const t of P.boxTimes) { if (best === null || Math.abs(t - cur) < Math.abs(best - cur)) best = t; }
  if (best === null || Math.abs(best - cur) > 0.6) return [];
  return P.boxes.filter(b => b.t === best);
}
function drawBoxes() {
  const cv = $('#overlay'), wrap = $('#viewWrap');
  const W = wrap.clientWidth, H = wrap.clientHeight;
  if (cv.width !== W || cv.height !== H) { cv.width = W; cv.height = H; }
  const ctx = cv.getContext('2d');
  ctx.clearRect(0, 0, W, H);
  const r = mediaRect();
  if (r && typeof stayDraw === 'function') stayDraw(ctx, r);      // 有効範囲の枠（stay.js）。検出枠の下に描く
  if (typeof AE !== 'undefined' && AE.on) return;                 // 有効範囲の枠を直している間は、検出枠を出さない（頂点が見にくくなる）
  const editing = typeof BE !== 'undefined' && BE.on;
  if (!editing && (!$('#vbBoxes').checked || !P.boxes.length)) return;
  if (!r) return;
  ctx.font = '12px system-ui, sans-serif'; ctx.textBaseline = 'top'; ctx.lineWidth = 2;
  for (const b of boxesNow()) {
    const x = r.x + b.x * r.w, y = r.y + b.y * r.h, w = b.w * r.w, h = b.h * r.h;
    const col = b.train != null ? (b.trainOff ? '#9aa0a6' : (b.trainSel ? '#ff9f1a' : '#ffd54f')) : (BOX_COLORS[b.c] || '#fff');
    ctx.lineWidth = b.train != null && !b.trainOff ? (b.trainSel ? 4 : 3) : 2;
    ctx.strokeStyle = col; ctx.globalAlpha = b.trainOff ? 0.45 : Math.max(0.35, Math.min(1, b.p + 0.3)); ctx.strokeRect(x, y, w, h);
    const label = (b.train != null ? `${b.trainAnchor ? t('crops_anchor') : t('box_train_tag')} #${b.train + 1}${b.trainOff ? ' ✕' : ''} · ` : '') + `${t('det_' + b.c) || b.c} ${(100 * b.p).toFixed(0)}%` + (b.sp ? ` · ${spLabel(b.sp)} ${(100 * (b.sp_p || 0)).toFixed(0)}%` : '');
    const tw = ctx.measureText(label).width + 8;
    ctx.globalAlpha = 0.85; ctx.fillStyle = col; ctx.fillRect(x, Math.max(0, y - 16), tw, 16);
    ctx.fillStyle = '#111'; ctx.fillText(label, x + 4, Math.max(0, y - 16) + 2);
    ctx.globalAlpha = 1;
  }
  if (typeof boxEditDraw === 'function') boxEditDraw(ctx, r);
}
function boxLoop() {
  cancelAnimationFrame(P.raf); P.raf = null;
  const v = player();
  if (!P.boxes.length || !$('#vbBoxes').checked) return;
  const step = () => { drawBoxes(); if (!v.paused && !v.ended) P.raf = requestAnimationFrame(step); else P.raf = null; };
  P.raf = requestAnimationFrame(step);
}

function wirePlayer() {
  const v = $('#player'), sl = $('#vbSlider');
  P.avi = (typeof AviPlayer === 'function') ? new AviPlayer($('#mjpeg')) : null;
  $('#vbPlay').onclick = togglePlay;
  $('#vbPrev').onclick = () => confirmOrStep(-1);
  $('#vbNext').onclick = () => confirmOrStep(1);
  $('#vbBack').onclick = () => stepFrame(-1); $('#vbFwd').onclick = () => stepFrame(1);
  $('#vbBack10').onclick = () => stepFrame(-10); $('#vbFwd10').onclick = () => stepFrame(10);
  $('#vbHome').onclick = () => seekEdge(false);
  for (const el of [v, P.avi].filter(Boolean)) {
    el.addEventListener('timeupdate', renderVideoBar);
    el.addEventListener('play', renderVideoBar); el.addEventListener('pause', renderVideoBar); el.addEventListener('ended', renderVideoBar);
    el.addEventListener('durationchange', () => { P.duration = el.duration || P.duration; renderVideoBar(); });
    ['timeupdate', 'seeked', 'loadedmetadata', 'pause', 'ended'].forEach(ev => el.addEventListener(ev, drawBoxes));
    el.addEventListener('play', boxLoop);
    el.addEventListener('play', barLoop);
  }
  $('#mjpeg').addEventListener('click', togglePlay);
  $('#photo').addEventListener('load', drawBoxes);
  window.addEventListener('resize', drawBoxes);
  syncPlayerControls();
  $('#vbBoxMode').addEventListener('change', () => { S.settings.box_mode = $('#vbBoxMode').value; applyBoxMode(); api('/api/settings', { box_mode: S.settings.box_mode }).catch(() => {}); });
  $('#vbOpenMode').addEventListener('change', () => { S.settings.open_mode = $('#vbOpenMode').value; api('/api/settings', { open_mode: S.settings.open_mode }).catch(() => {}); });
  $('#vbEnhance').addEventListener('change', () => { S.settings.enhance = parseInt($('#vbEnhance').value, 10) || 0; applyEnhance(); api('/api/settings', { enhance: S.settings.enhance }).catch(() => {}); });
  $('#vbBoxes').addEventListener('change', () => { S.settings.show_boxes = $('#vbBoxes').checked; drawBoxes(); boxLoop(); api('/api/settings', { show_boxes: S.settings.show_boxes }).catch(() => {}); });
  v.addEventListener('click', togglePlay);
  /* 進み具合の棒（つまみ）を手で動かす。
     動かしたら、その位置で止める: つまみを押した時点で再生を止め、離しても再生を再開しない（続きを見るには、再生のボタンか Space）。
     P.seeking（つまみを押している間。その間は、再生の側からつまみを動かさない）は、押した・離したで決める。
     以前は input で立てて change で下ろしていた。つまみを少し動かして元の位置で離すと、値が変わっていないので change が出ず、P.seeking が立ったままになり、
     再生していても、つまみが動かなくなっていた（つまみを押すだけで手が少しぶれると、これになる） */
  const hasMedia = pl => !pl.classList.contains('hidden') && !!pl.src;
  const seekStart = () => { const pl = player(); P.seeking = true; if (hasMedia(pl) && !pl.paused) pl.pause(); };
  const seekEnd = () => {
    if (!P.seeking) return;
    P.seeking = false;
    if (document.activeElement === sl) sl.blur();      // フォーカスが棒に残ると、Space や ← → が棒に取られて、画面の操作に届かない
    renderVideoBar();
  };
  sl.addEventListener('pointerdown', seekStart);
  sl.addEventListener('input', () => {
    const pl = player();
    if (!hasMedia(pl)) return;
    if (!pl.paused) pl.pause();                          // キーで動かしたときも、その位置で止める
    const dur = pl.duration || P.duration || 0;
    if (dur) { pl.currentTime = dur * sl.value / 1000; setText($('#vbInfo'), `${fmtSec(dur * sl.value / 1000)} / ${fmtSec(dur)}`); }
  });
  ['pointerup', 'pointercancel', 'change', 'blur'].forEach(ev => sl.addEventListener(ev, seekEnd));
  window.addEventListener('pointerup', seekEnd);         // 棒の外で離したとき
  window.addEventListener('blur', seekEnd);              // 押したまま、ほかの窓へ移ったとき
  document.querySelectorAll('button.spd').forEach(b => { b.onclick = () => setSpeed(parseFloat(b.dataset.v)); });
  $('#vbLoop').addEventListener('change', () => { S.settings.loop = $('#vbLoop').checked; v.loop = S.settings.loop; if (P.avi) P.avi.loop = S.settings.loop; api('/api/settings', { loop: S.settings.loop }).catch(() => {}); });
  // 再生バーの選択・チェック・スライダーは、変えたらフォーカスを外す（残っていると → ↓ などのキーが選択肢を動かし、画面の操作に届かない。
  // 「開いたら再生」を選んだあと → を押すと選択が「先頭で止める」「学習枠で止める」に変わってしまっていた）
  document.querySelectorAll('#videoBar select, #videoBar input').forEach(el => { el.addEventListener('change', () => el.blur()); });
  document.querySelectorAll('#videoBar button').forEach(el => { el.addEventListener('click', () => el.blur()); });
  if (typeof wireBoxEdit === 'function') wireBoxEdit();
}
