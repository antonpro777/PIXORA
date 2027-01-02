/* Pixora: сообщения, голосовые, меню, выбор, удаление */
(() => {
'use strict';
const area = document.querySelector('.chat-area');
const box = document.getElementById('messagesBox');
const dataNode = document.getElementById('chatData');
window.addEmoji = emoji => {
  const i = document.getElementById('messageInput'); if (!i) return;
  const a = i.selectionStart ?? i.value.length, b = i.selectionEnd ?? a;
  i.value = i.value.slice(0, a) + emoji + i.value.slice(b);
  i.setSelectionRange(a + emoji.length, a + emoji.length); updateComposerState();
};
// живой эквалайзер записи и ровные дорожки в предпросмотре
const drawBars = (canvas, values, progress = 0) => {
  const w = canvas.clientWidth || canvas.width, h = canvas.clientHeight || canvas.height, r = Math.min(devicePixelRatio || 1, 2);
  canvas.width = w * r; canvas.height = h * r;
  const g = canvas.getContext('2d'); g.scale(r, r); g.fillStyle = '#8b7df5';
  const count = values.length;
  for (let i = 0; i < count; i++) {
    const bar = Math.max(3, values[i] * h), x = i * w / count;
    g.globalAlpha = !progress || i / count <= progress ? 1 : .35;
    g.beginPath(); g.roundRect ? g.roundRect(x, (h - bar) / 2, 3, bar, 1.5) : g.rect(x, (h - bar) / 2, 3, bar); g.fill();
  }
};
window.drawWaveSamples = (canvas, samples, seed = 1, progress = 0) => {
  if (!canvas) return;
  const count = Math.max(12, Math.floor((canvas.clientWidth || canvas.width) / 5));
  const source = samples?.length ? samples : [0];
  const top = Math.max(.12, ...source);
  drawBars(canvas, Array.from({ length: count }, (_, i) => Math.min(1, (source[Math.floor(i * source.length / count)] || 0) / top)), progress);
};
window.drawVoiceWaveform = () => {
  const canvas = document.getElementById('voiceWaveform'); let recent = [];
  const draw = now => {
    voiceAnimation = requestAnimationFrame(draw);
    if (now - voiceLastSampleAt < 70) return;
    voiceLastSampleAt = now;
    const level = captureVoiceLevel(), count = Math.max(12, Math.floor(canvas.clientWidth / 5));
    voiceWaveformSamples.push(level);
    if (voiceWaveformSamples.length > 360) voiceWaveformSamples = voiceWaveformSamples.filter((_, i) => i % 2 === 0);
    recent = recent.concat(Math.min(1, level * 1.4)).slice(-count);
    drawBars(canvas, Array(count - recent.length).fill(0).concat(recent));
  };
  voiceAnimation = requestAnimationFrame(draw);
};
if (!box || !dataNode) return;

const data = JSON.parse(dataNode.textContent);
const me = data.me, peer = data.peer;
const $ = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
const svg = d => `<svg viewBox="0 0 24 24" aria-hidden="true">${d}</svg>`;
const ICON = {
  play: svg('<path class="fill" d="M8 5.5v13l11-6.5z"/>'),
  pause: svg('<path class="fill" d="M7 5h3.5v14H7zM13.5 5H17v14h-3.5z"/>'),
  copy: svg('<rect x="9" y="9" width="11" height="11" rx="2"/><path d="M5 15V5a1 1 0 0 1 1-1h10"/>'),
  forward: svg('<path d="m14 5 7 7-7 7M21 12H10a7 7 0 0 0-7 7"/>'),
  select: svg('<circle cx="12" cy="12" r="9"/><path d="m8 12 3 3 5-6"/>'),
  trash: svg('<path d="M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13M10 11v5M14 11v5"/>'),
  close: svg('<path d="m6 6 12 12M18 6 6 18"/>'),
  down: svg('<path d="m6 9 6 6 6-6"/>')
};
const fmt = s => { s = Math.max(0, Math.floor(Number(s) || 0)); return Math.floor(s / 60) + ':' + String(s % 60).padStart(2, '0'); };
const toast = t => window.toastMessenger?.(t);
const byId = id => document.getElementById('msg-' + id);
const idOf = row => Number(row.dataset.id);
const rows = () => [...box.querySelectorAll('.px-row[data-id]:not(.px-leaving)')];
const nearBottom = () => box.scrollHeight - box.scrollTop - box.clientHeight < 120;
const toBottom = smooth => box.scrollTo({ top: box.scrollHeight, behavior: smooth ? 'smooth' : 'instant' });
let lastId = 0, stick = true;

/* ---------- голосовые ---------- */
const BARS = 44, voices = new Set();
let playing = null, frame = 0;
function resample(values) {
  if (!values?.length) return null;
  const out = Array.from({ length: BARS }, (_, i) => {
    const a = Math.floor(i * values.length / BARS), b = Math.max(a + 1, Math.floor((i + 1) * values.length / BARS));
    return Math.max(...values.slice(a, b).map(Number));
  });
  const top = Math.max(.08, ...out);
  return out.map(v => Math.max(.12, Math.min(1, v / top)));
}
const duration = v => Number.isFinite(v.audio.duration) && v.audio.duration > 0 ? v.audio.duration : v.length;
function paint(v, now = 0) {
  const c = v.canvas, w = c.clientWidth, h = c.clientHeight, r = Math.min(devicePixelRatio || 1, 2);
  if (!w) return;
  if (c.width !== Math.round(w * r)) { c.width = Math.round(w * r); c.height = Math.round(h * r); }
  const g = c.getContext('2d'); g.setTransform(r, 0, 0, r, 0, 0); g.clearRect(0, 0, w, h);
  const progress = duration(v) ? Math.min(1, v.audio.currentTime / duration(v)) : 0;
  const color = getComputedStyle(c).color, step = w / BARS, bar = Math.max(2, step * .56);
  const head = progress * BARS, live = !v.audio.paused;
  for (let i = 0; i < BARS; i++) {
    let level = v.wave ? v.wave[i] : .25;
    const dist = Math.abs(i - head);
    if (live && dist < 5) level = Math.min(1, level * (1 + (1 - dist / 5) * .55 * Math.abs(Math.sin(now / 110 + i * 1.3))));
    const bh = Math.max(3, level * h), x = i * step, y = (h - bh) / 2;
    g.fillStyle = color;
    g.globalAlpha = i + .5 <= head ? 1 : .36;
    g.beginPath(); g.roundRect ? g.roundRect(x, y, bar, bh, bar / 2) : g.rect(x, y, bar, bh); g.fill();
  }
  g.globalAlpha = 1;
  v.time.textContent = live || v.audio.currentTime > 0 ? fmt(v.audio.currentTime) + ' / ' + fmt(duration(v)) : fmt(duration(v));
}
function loop(now) { if (!playing || playing.audio.paused) return; paint(playing, now); frame = requestAnimationFrame(loop); }
const sizeWatcher = new ResizeObserver(list => list.forEach(e => e.target.voice && paint(e.target.voice)));
async function decodeWave(v, url) {
  try {
    const Context = window.AudioContext || window.webkitAudioContext;
    const raw = await (await fetch(url)).arrayBuffer(), ctx = new Context();
    const buffer = await ctx.decodeAudioData(raw), channel = buffer.getChannelData(0), size = Math.max(1, Math.floor(channel.length / 180));
    v.wave = resample(Array.from({ length: 180 }, (_, i) => { let peak = 0; for (let j = i * size; j < (i + 1) * size && j < channel.length; j += 8) peak = Math.max(peak, Math.abs(channel[j])); return peak; }));
    v.length ||= buffer.duration; ctx.close(); paint(v);
  } catch (_) { /* формат не декодируется — остаётся ровная дорожка */ }
}
function voiceCard(msg) {
  const card = $('div', 'px-voice'), button = $('button', 'px-play'), middle = $('div', 'px-voice-mid');
  const canvas = $('canvas', 'px-wave'), info = $('div', 'px-voice-info'), time = $('span', 'px-voice-time'), speed = $('button', 'px-speed', '1×');
  const audio = new Audio(); audio.preload = 'metadata'; audio.src = msg.file_url;
  button.type = speed.type = 'button'; button.innerHTML = ICON.play; button.setAttribute('aria-label', 'Воспроизвести');
  info.append(time, speed); middle.append(canvas, info); card.append(button, middle);
  const v = { audio, canvas, time, wave: resample(msg.voice_waveform), length: msg.voice_duration || 0 };
  canvas.voice = v; voices.add(v); sizeWatcher.observe(canvas);
  button.onclick = () => {
    if (!audio.paused) return audio.pause();
    if (playing && playing !== v) playing.audio.pause();
    playing = v; audio.play().catch(() => toast('Не удалось воспроизвести голосовое сообщение.'));
  };
  audio.onplay = () => { button.innerHTML = ICON.pause; button.setAttribute('aria-label', 'Пауза'); cancelAnimationFrame(frame); frame = requestAnimationFrame(loop); };
  audio.onpause = () => { button.innerHTML = ICON.play; button.setAttribute('aria-label', 'Воспроизвести'); paint(v); };
  audio.onended = () => { audio.currentTime = 0; };
  audio.onloadedmetadata = audio.ontimeupdate = audio.onseeked = () => paint(v);
  speed.onclick = () => { const next = { 1: 1.5, 1.5: 2, 2: 1 }[audio.playbackRate] || 1; audio.playbackRate = audio.defaultPlaybackRate = next; speed.textContent = next + '×'; };
  const seek = e => { const r = canvas.getBoundingClientRect(); if (duration(v)) audio.currentTime = Math.max(0, Math.min(1, (e.clientX - r.left) / r.width)) * duration(v); paint(v); };
  canvas.onpointerdown = e => { if (selecting || e.button) return; canvas.setPointerCapture(e.pointerId); seek(e); };
  canvas.onpointermove = e => { if (canvas.hasPointerCapture(e.pointerId)) seek(e); };
  if (!v.wave) decodeWave(v, msg.file_url);
  return card;
}

/* ---------- отрисовка ---------- */
const dayKey = iso => { const d = iso ? new Date(iso) : new Date(); return d.getFullYear() + '-' + (d.getMonth() + 1) + '-' + d.getDate(); };
function dayLabel(iso) {
  const d = iso ? new Date(iso) : new Date();
  if (dayKey(iso) === dayKey()) return 'Сегодня';
  return d.toLocaleDateString(document.documentElement.lang || 'ru', { day: 'numeric', month: 'long', ...(d.getFullYear() !== new Date().getFullYear() && { year: 'numeric' }) });
}
function fixDays() {
  box.querySelectorAll('.px-day').forEach(e => e.remove());
  let previous = '';
  [...box.querySelectorAll('.px-row:not(.px-leaving)')].forEach(row => {
    const key = dayKey(row.dataset.at);
    if (key !== previous) { row.before($('div', 'px-day', dayLabel(row.dataset.at))); previous = key; }
  });
  box.classList.toggle('px-empty', !box.querySelector('.px-row:not(.px-leaving)'));
}
function setStatus(row, read) {
  const tick = row.querySelector('.px-tick'); if (!tick) return;
  tick.className = 'px-tick ' + (read ? 'read' : 'sent'); tick.textContent = read ? '✓✓' : '✓'; tick.title = read ? 'Прочитано' : 'Отправлено';
}
function render(msg) {
  const out = msg.sender_id === me;
  const row = $('div', 'px-row ' + (out ? 'out' : 'in'));
  if (msg.id) { row.id = 'msg-' + msg.id; row.dataset.id = msg.id; lastId = Math.max(lastId, msg.id); }
  row.dataset.at = msg.created_at || new Date().toISOString();
  const bubble = $('div', 'px-bubble');
  if (msg.forwarded_from) bubble.append($('div', 'px-forwarded', 'Переслано от ' + msg.forwarded_from));
  const url = msg.file_url, type = msg.file_type || '';
  if (type === 'call') {
    const cancelled = (msg.content || '').startsWith('Отменённый');
    bubble.append($('div', 'px-call', (cancelled ? '↙ Отменённый вызов' : '↙ Пропущенный вызов')));
  } else if (type === 'gift') {
    const card = $('div', 'chat-gift-card');
    card.style.setProperty('--gift-accent', msg.gift_accent || '#8174ff');
    if (msg.gift_background) card.style.setProperty('--gift-background', msg.gift_background);
    const info = $('div'); info.append($('span', 'gift-kicker', 'ПОДАРОК'), $('strong', '', msg.gift_title || 'Коллекционный подарок'), $('small', '', msg.gift_rarity || 'Редкий'));
    card.append($('div', 'gift-art', msg.gift_emoji || '✧'), info); bubble.append(card);
  } else if (url && type === 'voice') { bubble.classList.add('has-voice'); bubble.append(voiceCard(msg)); }
  else if (url && (type === 'image' || type === 'video')) {
    bubble.classList.add('has-media');
    const media = $(type === 'image' ? 'img' : 'video', type === 'image' ? 'px-media' : 'px-media px-circle'); media.src = url;
    const settle = () => { if (stick) toBottom(); };
    if (type === 'image') { media.alt = 'Фото'; media.onload = settle; media.onclick = () => { if (!selecting) window.open(url, '_blank', 'noopener'); }; }
    else { media.controls = true; media.playsInline = true; media.preload = 'metadata'; media.onloadedmetadata = settle; }
    bubble.append(media);
  } else if (url && type === 'audio') { const a = $('audio', 'px-audio'); a.controls = true; a.preload = 'metadata'; a.src = url; bubble.append(a); }
  else if (url) { const link = $('a', 'px-file', '📄 ' + (msg.file_name || 'Открыть файл')); link.href = url; link.target = '_blank'; link.rel = 'noopener'; bubble.append(link); }
  if (msg.content && type !== 'call' && type !== 'gift') { const text = $('div', 'px-text', msg.content); text.setAttribute('translate', 'no'); bubble.append(text); }
  const meta = $('span', 'px-meta');
  meta.append($('span', '', new Date(row.dataset.at).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })));
  if (out) meta.append($('span', 'px-tick'));
  bubble.append(meta);
  const check = $('span', 'px-check'); check.setAttribute('aria-hidden', 'true');
  row.append(check, bubble);
  if (out) setStatus(row, msg.is_read);
  return row;
}
function add(msg, animate) {
  if (msg.id && byId(msg.id)) return;
  const row = render(msg); if (animate) row.classList.add('px-new');
  box.insertBefore(row, msg.id ? box.querySelector('.px-pending') : null);
}

/* ---------- эффект распыления ---------- */
// один общий холст и один цикл на все удаляемые сообщения
let dust = null, dots = [], dustFrame = 0;
function particles(bubble, rect, budget) {
  const r = Math.min(devicePixelRatio || 1, 1.5);
  if (!dust) { dust = $('canvas', 'px-dust'); dust.width = innerWidth * r; dust.height = innerHeight * r; document.body.append(dust); dust.getContext('2d').scale(r, r); }
  const style = getComputedStyle(bubble), out = bubble.parentElement.classList.contains('out');
  const solid = out ? style.getPropertyValue('--px-out-solid') : style.backgroundColor, light = style.color;
  const count = Math.min(budget, Math.round(rect.width * rect.height / 40)), now = performance.now();
  for (let i = 0; i < count; i++) {
    const x = Math.random() * rect.width;
    dots.push({ x: rect.left + x, y: rect.top + Math.random() * rect.height, vx: 20 + Math.random() * 90, vy: -70 + Math.random() * 80, at: now + x / rect.width * 120, size: 1.5 + Math.random() * 2, color: i % 5 ? solid : light });
  }
  if (!dustFrame) dustFrame = requestAnimationFrame(drawDust);
}
function drawDust(now) {
  const g = dust.getContext('2d'); g.clearRect(0, 0, innerWidth, innerHeight);
  dots = dots.filter(d => now - d.at < 480);
  for (const d of dots) { const a = Math.max(0, now - d.at) / 1000; g.globalAlpha = 1 - a / .48; g.fillStyle = d.color; g.fillRect(d.x + d.vx * a, d.y + d.vy * a + 40 * a * a, d.size, d.size); }
  if (dots.length) dustFrame = requestAnimationFrame(drawDust); else { dust.remove(); dust = null; dustFrame = 0; }
}
// удаляет сразу; возвращает функцию отмены на случай ошибки сервера
function dissolve(list) {
  const gone = list.filter(row => row && !row.classList.contains('px-leaving'));
  if (!gone.length) return () => {};
  const limit = box.getBoundingClientRect(), calm = matchMedia('(prefers-reduced-motion: reduce)').matches;
  const visible = gone.map(row => [row.firstChild.nextSibling, row.firstChild.nextSibling.getBoundingClientRect()]).filter(([, r]) => r.bottom > limit.top && r.top < limit.bottom);
  const budget = Math.round(700 / Math.max(1, visible.length));
  if (!calm) visible.forEach(([bubble, rect]) => particles(bubble, rect, budget));
  let cancelled = false;
  const fades = gone.map(row => {
    row.classList.add('px-leaving'); selected.delete(idOf(row));
    return row.animate([{ opacity: 1, transform: 'none' }, { opacity: 0, transform: 'scale(.92)' }], { duration: calm ? 1 : 150, easing: 'ease-out', fill: 'forwards' });
  });
  updateBar();
  const timer = setTimeout(() => {
    if (cancelled) return;
    // остальные плавно съезжаются одним transform, без пересчёта высоты в каждом кадре
    const rest = [...box.children].filter(e => !e.classList.contains('px-leaving'));
    const before = new Map(rest.map(e => [e, e.getBoundingClientRect().top]));
    gone.forEach(row => { row.hidden = true; });
    fixDays();
    if (!calm) rest.forEach(e => { if (!e.isConnected) return; const shift = before.get(e) - e.getBoundingClientRect().top; if (Math.abs(shift) > 1) e.animate([{ transform: `translateY(${shift}px)` }, { transform: 'none' }], { duration: 200, easing: 'cubic-bezier(.2,.8,.3,1)' }); });
  }, calm ? 1 : 150);
  const finish = setTimeout(() => {
    gone.forEach(row => { row.querySelectorAll('audio,video').forEach(a => a.pause()); row.querySelectorAll('canvas.px-wave').forEach(c => { voices.delete(c.voice); sizeWatcher.unobserve(c); }); row.remove(); });
  }, 6000);
  return () => { cancelled = true; clearTimeout(timer); clearTimeout(finish); fades.forEach(f => f.cancel()); gone.forEach(row => { row.hidden = false; row.classList.remove('px-leaving'); }); fixDays(); };
}

/* ---------- выбор и меню ---------- */
const selected = new Set();
let selecting = false, menu = null;
const bar = $('div', 'px-selectbar');
bar.innerHTML = `<button type="button" data-act="close" aria-label="Отменить выбор">${ICON.close}</button><strong></strong><button type="button" data-act="forward">${ICON.forward}<span>Переслать</span></button><button type="button" data-act="delete" class="danger">${ICON.trash}<span>Удалить</span></button>`;
area.append(bar);
bar.onclick = e => {
  const act = e.target.closest('button')?.dataset.act;
  if (act === 'close') endSelect();
  if (act === 'forward') forward([...selected]);
  if (act === 'delete') askDelete([...selected]);
};
function updateBar() {
  bar.querySelector('strong').textContent = 'Выбрано: ' + selected.size;
  bar.querySelectorAll('[data-act=forward],[data-act=delete]').forEach(b => b.disabled = !selected.size);
}
function toggle(row) {
  const id = idOf(row); selected.has(id) ? selected.delete(id) : selected.add(id);
  row.classList.toggle('px-selected', selected.has(id)); updateBar();
  if (!selected.size) endSelect();
}
function startSelect(row) {
  closeMenu(); selecting = true; document.getElementById('messageInput')?.blur(); area.classList.add('px-selecting');
  if (row && !selected.has(idOf(row))) toggle(row); else updateBar();
}
function endSelect() {
  selecting = false; selected.clear(); area.classList.remove('px-selecting');
  box.querySelectorAll('.px-selected').forEach(r => r.classList.remove('px-selected'));
}
function closeMenu() { menu?.remove(); menu = null; }
function openMenu(row, x, y) {
  closeMenu();
  const text = row.querySelector('.px-text')?.textContent;
  menu = $('div', 'px-menu-layer'); const list = $('div', 'px-menu'); list.setAttribute('role', 'menu');
  const item = (icon, label, action, cls) => { const b = $('button', cls); b.type = 'button'; b.setAttribute('role', 'menuitem'); b.innerHTML = icon; b.append($('span', '', label)); b.onclick = () => { closeMenu(); action(); }; list.append(b); };
  if (text) item(ICON.copy, 'Копировать', () => navigator.clipboard.writeText(text).then(() => toast('Скопировано'), () => toast('Не удалось скопировать')));
  item(ICON.forward, 'Переслать', () => forward([idOf(row)]));
  item(ICON.select, 'Выбрать', () => startSelect(row));
  item(ICON.trash, 'Удалить', () => askDelete([idOf(row)]), 'danger');
  menu.append(list); document.body.append(menu); row.classList.add('px-focus');
  const bounds = { width: list.offsetWidth, height: list.offsetHeight }, height = window.visualViewport?.height || innerHeight;
  list.style.left = Math.max(8, Math.min(x, innerWidth - bounds.width - 8)) + 'px';
  list.style.top = Math.max(8, Math.min(y, height - bounds.height - 8)) + 'px';
  const layer = menu, remove = layer.remove.bind(layer);
  layer.remove = () => { row.classList.remove('px-focus'); remove(); };
  const opened = Date.now();
  layer.addEventListener('click', e => { if (e.target === layer && Date.now() - opened > 350) closeMenu(); });
  layer.addEventListener('contextmenu', e => { e.preventDefault(); if (Date.now() - opened > 500) closeMenu(); });
}
const realRow = t => t.closest?.('.px-row[data-id]:not(.px-leaving)');
let press = null, swallowUntil = 0, touching = false;
box.addEventListener('contextmenu', e => {
  const row = realRow(e.target); if (!row) return;
  e.preventDefault(); if (touching || selecting) return;
  openMenu(row, e.clientX, e.clientY);
});
box.addEventListener('pointerdown', e => {
  touching = e.pointerType !== 'mouse';
  const row = realRow(e.target); if (!row || !touching || selecting || e.target.closest('.px-play,.px-speed')) return;
  press = { x: e.clientX, y: e.clientY, timer: setTimeout(() => { swallowUntil = Date.now() + 700; navigator.vibrate?.(15); openMenu(row, press.x - 40, press.y + 10); press = null; }, 430) };
});
const cancelPress = () => { clearTimeout(press?.timer); press = null; };
box.addEventListener('pointermove', e => { if (press && Math.hypot(e.clientX - press.x, e.clientY - press.y) > 10) cancelPress(); });
['pointerup', 'pointercancel', 'scroll'].forEach(n => box.addEventListener(n, cancelPress, { passive: true }));
box.addEventListener('click', e => {
  if (Date.now() < swallowUntil) { swallowUntil = 0; e.preventDefault(); e.stopPropagation(); return; }
  if (!selecting) return;
  e.preventDefault(); e.stopPropagation();
  const row = realRow(e.target); if (row) toggle(row);
}, true);

/* ---------- диалоги ---------- */
function sheet(title, buttons) {
  const layer = $('div', 'px-sheet-layer'), card = $('div', 'px-sheet'); card.setAttribute('role', 'dialog'); card.setAttribute('aria-modal', 'true');
  card.append($('h3', '', title));
  buttons.forEach(([label, action, cls]) => { const b = $('button', cls, label); b.type = 'button'; b.onclick = () => { layer.remove(); action?.(); }; card.append(b); });
  layer.onclick = e => { if (e.target === layer) layer.remove(); };
  layer.append(card); document.body.append(layer);
}
async function api(url, body) {
  const response = await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  const result = await response.json().catch(() => ({}));
  if (!response.ok || !result.success) throw new Error(result.error || 'Нет связи с сервером');
  return result;
}
function askDelete(ids) {
  if (!ids.length) return;
  const remove = async mode => {
    const restore = dissolve(ids.map(byId)); endSelect();
    try { await api('/delete_message', { msg_ids: ids, mode }); }
    catch (error) { restore(); toast(error.message); }
  };
  const allMine = ids.every(id => byId(id)?.classList.contains('out'));
  const buttons = [];
  if (allMine) buttons.push(['Удалить у себя и у ' + (data.peerName || 'собеседника'), () => remove('everyone'), 'danger']);
  buttons.push(['Удалить только у себя', () => remove('for_me'), 'danger'], ['Отмена']);
  sheet(ids.length > 1 ? 'Удалить сообщения (' + ids.length + ')?' : 'Удалить сообщение?', buttons);
}
function forward(ids) {
  if (!ids.length) return;
  if (ids.length > 20) return toast('За раз можно переслать не больше 20 сообщений.');
  const people = [...document.querySelectorAll('#userList a.user-item')].map(link => [
    link.querySelector('.chat-name')?.textContent.trim(),
    async () => {
      try { await api('/api/messages/forward', { message_ids: ids.sort((a, b) => a - b), recipient_id: new URL(link.href).searchParams.get('to') }); toast('Переслано'); endSelect(); }
      catch (error) { toast(error.message); }
    }
  ]).filter(entry => entry[0]);
  sheet('Переслать', [...people, ['Отмена']]);
}

/* ---------- отправка ---------- */
let queue = Promise.resolve();
window.sendMessage = event => {
  event.preventDefault();
  const input = document.getElementById('messageInput'), fileInput = document.getElementById('fileInput');
  const content = input.value.trim(), voice = window.pendingVoiceBlob;
  const waveform = [...(window.pendingVoiceWaveform || [])], length = window.pendingVoiceDuration || 0;
  const file = voice ? new File([voice], 'voice-message.webm', { type: voice.type || 'audio/webm' }) : fileInput?.files?.[0] || null;
  if (!content && !file) return;
  const localUrl = file ? URL.createObjectURL(file) : null;
  const kind = voice ? 'voice' : file ? (file.type.match(/^(image|video|audio)\//)?.[1] || 'document') : null;
  const row = render({ sender_id: me, content, file_url: localUrl, file_type: kind, file_name: file?.name, voice_waveform: waveform, voice_duration: length });
  row.classList.add('px-pending', 'px-new'); box.append(row); fixDays(); toBottom(true); stick = true;
  const form = new FormData();
  form.append('recipient_id', peer); form.append('content', content);
  if (file) form.append('file', file);
  if (voice) { form.append('message_kind', 'voice'); form.append('voice_waveform', JSON.stringify(waveform)); form.append('voice_duration', String(length)); }
  input.value = '';
  if (file) { clearFilePreview(); window.pendingVoiceBlob = null; window.pendingVoiceWaveform = []; window.pendingVoiceDuration = 0; document.getElementById('voicePreviewStatus')?.classList.remove('active'); document.getElementById('messageForm').classList.remove('is-voice-preview'); }
  updateComposerState();
  queue = queue.then(async () => {
    try {
      const response = await fetch('/send', { method: 'POST', body: form });
      const result = await response.json().catch(() => ({}));
      if (!response.ok || !result.success) throw new Error(result.error || 'Не удалось отправить сообщение');
      if (byId(result.id)) row.remove();
      else {
        row.id = 'msg-' + result.id; row.dataset.id = result.id; if (result.created_at) row.dataset.at = result.created_at;
        row.classList.remove('px-pending'); setStatus(row, false); lastId = Math.max(lastId, result.id);
      }
      window.playAppNotificationSound?.('sent');
    } catch (error) {
      row.remove(); toast(error.message);
      if (voice) { window.pendingVoiceBlob = voice; beginVoicePreview(voice, waveform, length); }
      else {
        if (!input.value) input.value = content;
        if (file) { const transfer = new DataTransfer(); transfer.items.add(file); fileInput.files = transfer.files; previewSelectedFile(); }
      }
      updateComposerState();
    }
    fixDays();
  });
};

/* ---------- синхронизация ---------- */
let polling = false, syncing = false;
async function poll() {
  if (polling || document.hidden) return; polling = true;
  try {
    const result = await (await fetch(`/get_new_messages?recipient_id=${peer}&last_id=${lastId}`, { cache: 'no-store' })).json();
    const fresh = (result.messages || []).filter(m => !byId(m.id));
    if (fresh.length) {
      const follow = nearBottom();
      // своё сообщение, которое ещё отправляется, появится после ответа /send
      const incoming = fresh.filter(m => m.sender_id !== me || !box.querySelector('.px-pending'));
      incoming.forEach(m => add(m, true)); fixDays();
      if (follow) toBottom(true);
      if (incoming.some(m => m.sender_id === peer)) {
        window.playAppNotificationSound?.('incoming');
        api('/mark_read', { sender_id: peer }).catch(() => {});
      }
    }
  } catch (_) {} finally { polling = false; }
}
async function sync() {
  if (syncing || document.hidden) return; syncing = true;
  try {
    const state = await (await fetch('/api/message_visibility?recipient_id=' + peer, { cache: 'no-store' })).json();
    dissolve((state.messages || []).filter(m => m.is_deleted || m.hidden_for_me).map(m => byId(m.id)));
    if (rows().some(r => r.classList.contains('out') && !r.querySelector('.px-tick.read'))) {
      const statuses = await (await fetch('/api/message_statuses?recipient_id=' + peer, { cache: 'no-store' })).json();
      (statuses.messages || []).forEach(m => { const row = byId(m.id); if (row) setStatus(row, m.is_read); });
    }
  } catch (_) {} finally { syncing = false; }
}

/* ---------- прокрутка и клавиатура ---------- */
const down = $('button', 'px-down'); down.type = 'button'; down.innerHTML = ICON.down; down.setAttribute('aria-label', 'К последним сообщениям'); area.append(down);
down.onclick = () => toBottom(true);
const placeDown = () => { down.style.bottom = (area.getBoundingClientRect().bottom - box.getBoundingClientRect().bottom + 12) + 'px'; };
box.addEventListener('scroll', () => { stick = nearBottom(); placeDown(); down.classList.toggle('show', box.scrollHeight - box.scrollTop - box.clientHeight > 300); }, { passive: true });
const viewport = window.visualViewport;
function fit() {
  if (innerWidth <= 768 && viewport) document.documentElement.style.setProperty('--px-vh', viewport.height + 'px');
  else document.documentElement.style.removeProperty('--px-vh');
  if (viewport && innerWidth <= 768) window.scrollTo(0, 0);
  if (stick) requestAnimationFrame(() => toBottom());
}
viewport?.addEventListener('resize', fit); addEventListener('resize', fit);
document.querySelector('.chat-send-btn')?.addEventListener('pointerdown', e => e.preventDefault());
document.addEventListener('keydown', e => {
  if (e.key !== 'Escape') return;
  const sheetLayer = document.querySelector('.px-sheet-layer');
  if (sheetLayer) sheetLayer.remove(); else if (menu) closeMenu(); else if (selecting) endSelect();
});
document.addEventListener('visibilitychange', () => { if (!document.hidden) { poll(); sync(); } });
new MutationObserver(() => voices.forEach(v => paint(v))).observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });

data.messages.forEach(m => add(m));
if (data.messages.some(m => m.sender_id === peer && !m.is_read)) api('/mark_read', { sender_id: peer }).catch(() => {});
fixDays(); fit(); toBottom(); placeDown();
setInterval(poll, 2500); setInterval(sync, 4000); sync();
})();
