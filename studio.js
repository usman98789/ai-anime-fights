/* Fight Studio: colour looks, mirror flip, captions and music for a clip.
   Classic script, no dependencies. Exposes window.FightStudio.

   One look definition drives two renderers:
   - CSS filter + blended overlay layers, for cross-origin player iframes
   - a WebGL shader doing the same maths, for the owner's own video files
   Captions are always drawn by drawText(), so preview and export are identical. */
(function () {
'use strict';

// ---------------------------------------------------------------- looks
// steps:  CSS filter functions, applied in order
// tints:  [blend mode, colour, alpha]. "screen" colours the shadows, "multiply" the highlights
// vig:    how dark the corners get, 0 to 1
const LOOKS = [
  { id: 'none', name: 'Original', steps: [], tints: [], vig: 0 },
  { id: 'teal', name: 'Teal and orange', steps: [['brightness', 1.1], ['contrast', 1.45], ['saturate', 1.3]], tints: [['screen', '#003a46', .45], ['multiply', '#ffcf98', .65]], vig: .35 },
  { id: 'cold', name: 'Cold night', steps: [['saturate', .6], ['brightness', 1], ['contrast', 1.5]], tints: [['multiply', '#84b2ff', .7], ['screen', '#071c44', .5]], vig: .55 },
  { id: 'blood', name: 'Blood red', steps: [['grayscale', .8], ['brightness', 1.2], ['contrast', 1.7]], tints: [['multiply', '#ff4030', .8], ['screen', '#2c0000', .7]], vig: .6 },
  { id: 'film', name: 'Faded film', steps: [['contrast', 1.06], ['saturate', .6], ['sepia', .28], ['brightness', 1.05]], tints: [['screen', '#24243a', .6], ['multiply', '#fff0d2', .7]], vig: .25 },
  { id: 'noir', name: 'Noir', steps: [['grayscale', 1], ['brightness', 1.15], ['contrast', 1.5]], tints: [], vig: .7 },
  { id: 'neon', name: 'Neon', steps: [['hue-rotate', -22], ['saturate', 1.7], ['brightness', 1.08], ['contrast', 1.4]], tints: [['screen', '#40006e', .4], ['multiply', '#c9f0ff', .5]], vig: .35 },
  { id: 'gold', name: 'Golden hour', steps: [['sepia', .3], ['saturate', 1.45], ['contrast', 1.12], ['brightness', 1.08]], tints: [['multiply', '#ffc878', .65], ['screen', '#401800', .4]], vig: .25 },
  { id: 'bleach', name: 'Bleach bypass', steps: [['saturate', .35], ['brightness', 1.15], ['contrast', 1.45]], tints: [], vig: .3 },
  { id: 'dream', name: 'Dream', steps: [['contrast', 1.05], ['brightness', 1.14], ['saturate', 1.25]], tints: [['screen', '#5c2a6c', .3], ['multiply', '#ffe4f4', .8]], vig: 0 },
  { id: 'ink', name: 'Manga ink', steps: [['grayscale', 1], ['brightness', 1.5], ['contrast', 2.8]], tints: [['multiply', '#fff6e4', 1]], vig: 0 },
  { id: 'toxic', name: 'Toxic', steps: [['hue-rotate', 18], ['saturate', .85], ['brightness', 1.1], ['contrast', 1.5]], tints: [['multiply', '#c4ff8c', .7], ['screen', '#00260c', .6]], vig: .5 },
  { id: 'tape', name: 'Old tape', steps: [['saturate', 1.6], ['brightness', 1.05], ['contrast', 1.28], ['hue-rotate', 8]], tints: [['screen', '#3a1030', .5], ['multiply', '#fff0c8', .6]], vig: .4 }
];
const lookOf = id => LOOKS.find(l => l.id === id) || LOOKS[0];
const NEUTRAL = { grayscale: 0, sepia: 0, 'hue-rotate': 0 };          // every other step is neutral at 1
const MAX_STEPS = 6, MAX_TINTS = 3, VIG_START = .4;

// Strength moves every number from "does nothing" to its full value.
function resolve(id, strength) {
  const look = lookOf(id), s = strength / 100;
  return {
    steps: look.steps.map(([f, v]) => { const n = NEUTRAL[f] === undefined ? 1 : 0; return [f, n + (v - n) * s]; }),
    tints: look.tints.map(([m, c, a]) => [m, c, a * s]),
    vig: look.vig * s
  };
}

// Renderer 1: CSS
const cssFilter = r => r.steps.map(([f, v]) => `${f}(${+v.toFixed(4)}${f === 'hue-rotate' ? 'deg' : ''})`).join(' ');
function cssLayers(r) {
  const out = r.tints.map(([mode, colour, a]) => {
    const d = el('i', { class: 'stu-tint' });
    d.style.cssText = `background:${colour};opacity:${a.toFixed(4)};mix-blend-mode:${mode}`;
    return d;
  });
  if (r.vig) {
    const d = el('i', { class: 'stu-tint' });
    d.style.background = `radial-gradient(ellipse farthest-corner at center,rgba(0,0,0,0) ${VIG_START * 100}%,rgba(0,0,0,${r.vig.toFixed(4)}) 100%)`;
    out.push(d);
  }
  return out;
}

// Renderer 2: the same filter functions as 3x3 matrix + offset, from the Filter Effects spec
function stepMatrix(f, v) {
  const m = (a, b) => [a, b || 0];
  if (f === 'brightness') return m([v, 0, 0, 0, v, 0, 0, 0, v]);
  if (f === 'contrast') return m([v, 0, 0, 0, v, 0, 0, 0, v], .5 - .5 * v);
  if (f === 'grayscale') {
    const g = 1 - v;
    return m([.2126 + .7874 * g, .7152 - .7152 * g, .0722 - .0722 * g, .2126 - .2126 * g, .7152 + .2848 * g, .0722 - .0722 * g, .2126 - .2126 * g, .7152 - .7152 * g, .0722 + .9278 * g]);
  }
  if (f === 'sepia') {
    const g = 1 - v;
    return m([.393 + .607 * g, .769 - .769 * g, .189 - .189 * g, .349 - .349 * g, .686 + .314 * g, .168 - .168 * g, .272 - .272 * g, .534 - .534 * g, .131 + .869 * g]);
  }
  if (f === 'saturate') return m([.213 + .787 * v, .715 - .715 * v, .072 - .072 * v, .213 - .213 * v, .715 + .285 * v, .072 - .072 * v, .213 - .213 * v, .715 - .715 * v, .072 + .928 * v]);
  if (f === 'hue-rotate') {
    const c = Math.cos(v * Math.PI / 180), s = Math.sin(v * Math.PI / 180);
    return m([.213 + c * .787 - s * .213, .715 - c * .715 - s * .715, .072 - c * .072 + s * .928,
      .213 - c * .213 + s * .143, .715 + c * .285 + s * .14, .072 - c * .072 - s * .283,
      .213 - c * .213 - s * .787, .715 - c * .715 + s * .715, .072 + c * .928 + s * .072]);
  }
  return m([1, 0, 0, 0, 1, 0, 0, 0, 1]);
}
const rgb = hex => [1, 3, 5].map(i => parseInt(hex.slice(i, i + 2), 16) / 255);

// ---------------------------------------------------------------- presets
const TEXT_STYLES = [['bold', 'Bold'], ['outline', 'Outline'], ['box', 'Boxed'], ['anime', 'Impact'], ['clean', 'Clean']];
const TEXT_COLOURS = [['#ffffff', 'White'], ['#ffd60a', 'Yellow'], ['#ff3b20', 'Red'], ['#38e1ff', 'Cyan'], ['#0f0e11', 'Black']];
const MAX_TEXTS = 8;
const caption = (text, x, y, size, style, color) => ({ text, x, y, size, style, color });
const brandCaption = () => ({ ...caption('makeanime.app', .5, .17, 9, 'bold', '#ffffff'), followPicture: true });
const clamp = (v, lo, hi, d) => { v = typeof v === 'number' && isFinite(v) ? v : d; return Math.min(hi, Math.max(lo, v)); };
const colour = c => /^#[0-9a-f]{6}$/i.test(c) ? c : '#ffffff';
const BUILT_IN = [
  { id: 'b-makeanime', name: 'makeanime.app', look: 'teal', flip: true, texts: [brandCaption()] },
  { id: 'b-fight', name: 'Fight night', look: 'teal', texts: [caption('Wait for it', .5, .2, 11, 'anime', '#ffd60a')] },
  { id: 'b-blood', name: 'Blood moon', look: 'blood', texts: [caption('Final round', .5, .2, 12, 'anime', '#ff3b20')] },
  { id: 'b-mirror', name: 'Midnight mirror', look: 'cold', flip: true, texts: [caption('Who wins this?', .5, .18, 8, 'outline', '#ffffff')] },
  { id: 'b-neon', name: 'Neon rush', look: 'neon', flip: true },
  { id: 'b-ink', name: 'Ink panel', look: 'ink', strength: 85, texts: [caption('Part 1', .5, .16, 8, 'box', '#ff3b20')] },
  { id: 'b-film', name: 'Lost episode', look: 'film', texts: [caption('the episode they never aired', .5, .7, 6, 'clean', '#ffffff')] },
  { id: 'b-gold', name: 'Last sunset', look: 'gold' }
].map(p => clean(p));

// Anything read from storage goes through here, so bad data can never reach a style.
function clean(p) {
  p = p && typeof p === 'object' ? p : {};
  return {
    id: String(p.id || ''), name: String(p.name || 'Untitled').slice(0, 40), look: lookOf(p.look).id,
    strength: clamp(p.strength, 0, 100, 100), flip: !!p.flip, fit: p.fit === 'fill' ? 'fill' : 'fit',
    texts: (Array.isArray(p.texts) ? p.texts : []).slice(0, MAX_TEXTS).map(t => {
      const text = String(t && t.text || '').slice(0, 200);
      // Upgrade the old Auto edit template without changing custom Studio positioning.
      if (text.trim().toLowerCase() === 'makeanime.app' && t.style === 'anime' &&
          t.color === '#ffd60a' && t.x === .5 && (t.y === .17 || t.y === .945)) return brandCaption();
      const oldBrand = text === 'makeanime.app' && t.style === 'bold' && t.color === '#ffffff' &&
        t.size === 9 && t.x === .5 && t.y === .115;
      return { text, x: clamp(t && t.x, 0, 1, .5), y: clamp(t && t.y, 0, 1, .2), size: clamp(t && t.size, 4, 20, 8),
        followPicture: t?.followPicture === true || (oldBrand && t.followPicture == null),
        style: TEXT_STYLES.some(s => s[0] === (t && t.style)) ? t.style : 'outline', color: colour(t && t.color) };
    }),
    musicId: p.musicId ? String(p.musicId) : null, musicName: String(p.musicName || '').slice(0, 120),
    musicStart: clamp(p.musicStart, 0, 3600, 0), musicVol: clamp(p.musicVol, 0, 100, 60), clipVol: clamp(p.clipVol, 0, 100, 100)
  };
}
const copy = o => JSON.parse(JSON.stringify(o));
const store = {
  get(k, d) { try { const v = JSON.parse(localStorage.getItem('fightstudio-' + k)); return v === null ? d : v; } catch (e) { return d; } },
  set(k, v) { try { localStorage.setItem('fightstudio-' + k, JSON.stringify(v)); return true; } catch (e) { return false; } }
};
const readSaved = () => { const a = store.get('presets', []); return (Array.isArray(a) ? a : []).map(clean).filter(p => p.id); };
let saved = readSaved();
const all = () => saved.concat(BUILT_IN);
const find = id => all().find(p => p.id === id);
function writeSaved() {
  const ok = store.set('presets', saved);
  dispatchEvent(new CustomEvent('fightstudio:presets'));
  return ok;
}
addEventListener('storage', e => { if (e.key === 'fightstudio-presets') { saved = readSaved(); dispatchEvent(new CustomEvent('fightstudio:presets')); if (ui) drawPresets(); } });

// ---------------------------------------------------------------- blobs (IndexedDB, with a memory fallback)
const memory = new Map();
let dbp = null;
function idb(mode, run) {
  dbp = dbp || new Promise((ok, no) => {
    const r = indexedDB.open('fightstudio', 1);
    r.onupgradeneeded = () => r.result.createObjectStore('blobs');
    r.onsuccess = () => ok(r.result); r.onerror = r.onblocked = () => no(r.error);
  });
  return dbp.then(db => new Promise((ok, no) => {
    const t = db.transaction('blobs', mode), q = run(t.objectStore('blobs'));
    t.oncomplete = () => ok(q.result); t.onerror = t.onabort = () => no(t.error);
  }));
}
const blobs = {
  async get(k) { if (memory.has(k)) return memory.get(k); try { return await idb('readonly', s => s.get(k)); } catch (e) { return undefined; } },
  // Resolves true if it will still be there after a reload.
  async set(k, v) { memory.set(k, v); try { await idb('readwrite', s => s.put(v, k)); return true; } catch (e) { return false; } },
  async del(k) { memory.delete(k); try { await idb('readwrite', s => s.delete(k)); } catch (e) { /* nothing stored */ } },
  async keys() { try { return await idb('readonly', s => s.getAllKeys()); } catch (e) { return []; } }
};

// ---------------------------------------------------------------- small helpers
function el(tag, props, ...kids) {
  const n = document.createElement(tag);
  for (const k in props || {}) {
    const v = props[k];
    if (v === null || v === undefined || v === false) continue;
    if (k === 'text') n.textContent = v;
    else if (k.startsWith('on')) n.addEventListener(k.slice(2), v);
    else n.setAttribute(k, v === true ? '' : v);
  }
  n.append(...kids.filter(k => k !== null && k !== undefined));
  return n;
}
const ICONS = {                                                       // original line icons
  heart: 'M12 20 4 12a4.8 4.8 0 0 1 8-5 4.8 4.8 0 0 1 8 5z', talk: 'M4 5h16v11h-8l-5 4v-4H4z', keep: 'M6 4h12v16l-6-5-6 5z',
  send: 'M13 5l7 7-7 7v-4c-5 0-7 1-9 4 0-6 3-10 9-10z', home: 'M4 11l8-7 8 7v9h-5v-6H9v6H4z', find: 'M10.5 4a6.5 6.5 0 1 1 0 13 6.5 6.5 0 0 1 0-13zM15.5 15.5L21 21',
  plus: 'M12 6v12M6 12h12M3 4h18v16H3z', mail: 'M3 6h18v13H3zM3 7l9 7 9-7', user: 'M12 4a4 4 0 1 1 0 8 4 4 0 0 1 0-8zM4 21c0-5 4-7 8-7s8 2 8 7', note: 'M9 18V5l10-2v13M9 18a3 3 0 1 1-6 0 3 3 0 0 1 6 0zM19 16a3 3 0 1 1-6 0 3 3 0 0 1 6 0z'
};
function icon(name) {
  const ns = 'http://www.w3.org/2000/svg', s = document.createElementNS(ns, 'svg'), p = document.createElementNS(ns, 'path');
  s.setAttribute('viewBox', '0 0 24 24'); s.setAttribute('aria-hidden', 'true'); p.setAttribute('d', ICONS[name]); s.append(p);
  return s;
}
const clock = s => { s = Math.max(0, Math.round(s || 0)); return Math.floor(s / 60) + ':' + String(s % 60).padStart(2, '0'); };
const PLATFORM = { tt: 'TikTok', yt: 'YouTube', ig: 'Instagram' };

// ---------------------------------------------------------------- captions
// Laid out in a 1080-wide reference frame, then scaled, so line breaks never differ between sizes.
const REF = 1080;
const DISPLAY = '"Dela Gothic One",Impact,sans-serif', BODY = '"Zen Kaku Gothic New","Arial Black",system-ui,sans-serif';
const measure = document.createElement('canvas').getContext('2d');
function layout(t, frameW) {
  const display = t.style === 'anime' || t.style === 'bold';
  const fontFor = px => (t.style === 'clean' ? 500 : display ? 400 : 700) + ` ${px}px ` + (display ? DISPLAY : BODY);
  let px = t.size / 100 * REF, font = fontFor(px);
  measure.font = font;
  const max = frameW * (t.style === 'bold' ? .80 : .92), wide = s => measure.measureText(s).width, lines = [];
  // A domain must stay intact and retain its case, even with a large display font.
  const domain = /^(?:[a-z0-9-]+\.)+[a-z]{2,}$/i.test(t.text.trim());
  const source = domain ? t.text.trim() : t.style === 'anime' ? t.text.toUpperCase() : t.text;
  if (domain && wide(source) > max) {
    px = Math.max(1, Math.floor(px * max / wide(source)));
    measure.font = font = fontFor(px);
    // Font hinting can round glyph widths up after resizing.
    while (px > 1 && wide(source) > max) measure.font = font = fontFor(--px);
  }
  for (const para of source.split('\n')) {
    let line = '';
    for (const word of para.split(/\s+/)) {
      if (line && wide(line + ' ' + word) > max) { lines.push(line); line = ''; }
      line = line ? line + ' ' + word : word;
      while (wide(line) > max && [...line].length > 1) {              // a single word wider than the frame
        const c = [...line]; let n = c.length - 1;
        while (n > 1 && wide(c.slice(0, n).join('')) > max) n--;
        lines.push(c.slice(0, n).join('')); line = c.slice(n).join('');
      }
    }
    lines.push(line);
  }
  const lh = px * (t.style === 'box' ? 1.5 : 1.18), widths = lines.map(wide);
  return { px, font, lines, widths, lh, w: Math.max(...widths, 1), h: lh * lines.length, pad: px * .7 };
}
// Draws one caption centred on 0,0 in reference units.
function drawText(c, t, L) {
  c.font = L.font; c.textAlign = 'center'; c.textBaseline = 'middle'; c.lineJoin = 'round';
  const px = L.px, at = i => (i - (L.lines.length - 1) / 2) * L.lh, each = fn => L.lines.forEach((s, i) => s && fn(s, at(i) + px * .03, L.widths[i], at(i)));
  if (t.style === 'bold') {
    c.strokeStyle = '#000'; c.lineWidth = px * .16; c.fillStyle = t.color;
    each((s, y, w, mid) => {
      const metrics = c.measureText(s);
      const center = mid + (metrics.actualBoundingBoxAscent - metrics.actualBoundingBoxDescent) / 2;
      c.strokeText(s, 0, center); c.fillText(s, 0, center);
    });
  } else if (t.style === 'anime') {
    c.transform(1, -.07, -.14, 1, 0, 0);
    c.strokeStyle = c.fillStyle = '#0f0e11'; c.lineWidth = px * .34; each((s, y) => c.strokeText(s, px * .05, y + px * .06));
    c.strokeStyle = '#fff'; c.lineWidth = px * .17; each((s, y) => c.strokeText(s, 0, y));
    c.fillStyle = t.color === '#ffffff' ? '#0f0e11' : t.color; each((s, y) => c.fillText(s, 0, y));
  } else if (t.style === 'box') {
    const [r, g, b] = rgb(t.color), dark = .299 * r + .587 * g + .114 * b > .55;
    c.fillStyle = t.color; each((s, y, w, mid) => c.fillRect(-w / 2 - px * .35, mid - L.lh / 2 - .5, w + px * .7, L.lh + 1));
    c.fillStyle = dark ? '#0f0e11' : '#fff'; each((s, y) => c.fillText(s, 0, y));
  } else if (t.style === 'clean') {
    c.shadowColor = 'rgba(0,0,0,.75)'; c.shadowBlur = px * .22 * c.getTransform().a; c.fillStyle = t.color; each((s, y) => c.fillText(s, 0, y));
  } else {
    c.strokeStyle = t.color === '#0f0e11' ? '#fff' : '#0f0e11'; c.lineWidth = px * .24; each((s, y) => c.strokeText(s, 0, y));
    c.fillStyle = t.color; each((s, y) => c.fillText(s, 0, y));
  }
}
// The width captions are sized against. Wide boxes use their height so text is not enormous.
const baseWidth = (w, h) => Math.min(w, h * .75);
// Use the actual video dimensions for files. Dashboard embeds may only have a landscape flag.
function captionY(t, L, source, fit) {
  if (!t.followPicture || t.text !== 'makeanime.app') return t.y;
  const width = source?.videoWidth || source?.width, height = source?.videoHeight || source?.height;
  const ratio = width && height ? width / height : source?.w ? 16 / 9 : 0;
  if (!ratio) return .17;
  const fittedHeight = fit === 'fill' ? OUT_H : Math.min(OUT_H, 2 * Math.round(OUT_W / ratio / 2));
  measure.font = L.font;
  const ink = measure.measureText(t.text);
  const inkHeight = ink.actualBoundingBoxAscent + ink.actualBoundingBoxDescent + L.px * .16;
  return Math.max(.115, ((OUT_H - fittedHeight - inkHeight) / 2 - 48) / OUT_H);
}
function textCanvas(t, w, h, source, fit) {
  const base = baseWidth(w, h), k = base / REF, L = layout(t, w / k), c = document.createElement('canvas'), dpr = Math.min(3, window.devicePixelRatio || 1);
  const cw = (L.w + L.pad * 2) * k, ch = (L.h + L.pad * 2) * k;
  c.width = Math.ceil(cw * dpr); c.height = Math.ceil(ch * dpr); c.style.width = cw + 'px'; c.style.height = ch + 'px';
  const x = c.getContext('2d'); x.scale(c.width / cw * k, c.height / ch * k); x.translate(L.w / 2 + L.pad, L.h / 2 + L.pad);
  drawText(x, t, L);
  return { canvas: c, w: L.w * k / w, h: L.h * k / h, y: captionY(t, L, source, fit) };
}
let fonts = null;
function loadFonts() {
  return fonts = fonts || (document.fonts ? Promise.race([
    Promise.all(['400 40px "Dela Gothic One"', '500 40px "Zen Kaku Gothic New"', '700 40px "Zen Kaku Gothic New"'].map(f => document.fonts.load(f, 'Aa1').catch(() => 0))),
    new Promise(r => setTimeout(r, 4000))]) : Promise.resolve());
}

// ---------------------------------------------------------------- sound for an embed
const live = new Set();                                               // every sound session now running
// Plays a preset's music in step with an embedded player at the selected levels.
function embedSound(frame, clip, preset, report) {
  const say = report || (() => {});
  let music = null, musicId = null, url = '', playing = false, dead = false, last = 0, quiet = false, retry = null, heard = false;
  const post = (msg, origin) => { try { frame.contentWindow.postMessage(msg, origin); } catch (e) { /* frame gone */ } };
  const tt = (type, value) => post({ 'x-tiktok-player': true, type, value }, 'https://www.tiktok.com');
  const yt = (func, ...args) => post(JSON.stringify({ event: 'command', func, args }), 'https://www.youtube.com');
  function clipVolume() {
    const v = preset.clipVol;
    if (v >= 100 && !quiet) return;                                   // never touch a clip nobody turned down
    quiet = v < 100;
    if (clip.p === 'tt') tt(v < 50 ? 'mute' : 'unMute');              // TikTok's player has no volume message
    if (clip.p === 'yt') { yt(v ? 'unMute' : 'mute'); yt('setVolume', v); }
  }
  function start() {
    if (!music || dead) return;
    music.play().then(() => say('music', true)).catch(() => {
      say('music', false);
      if (!retry) { retry = () => { retry = null; if (playing) start(); }; addEventListener('pointerdown', retry, { once: true, capture: true }); }
    });
  }
  function setPlaying(on) {
    if (on === playing) return;
    playing = on; say('playing', on);
    if (!music) return;
    if (on) start(); else music.pause();
  }
  function tick(t) {
    if (t < last - 1 && music) music.currentTime = preset.musicStart;                 // the clip looped or was rewound
    if (t > last && t - last < 2) setPlaying(true);
    last = t;
  }
  function hear(e) {
    if (e.source !== frame.contentWindow) return;
    let d = e.data;
    if (e.origin === 'https://www.tiktok.com' && d && d['x-tiktok-player']) {
      heard = true;
      if (d.type === 'onPlayerReady') clipVolume();
      if (d.type === 'onStateChange') { if (d.value === 1) { clipVolume(); setPlaying(true); } else if (d.value === 0 || d.value === 2) setPlaying(false); }
      if (d.type === 'onCurrentTime' && d.value) tick(d.value.currentTime);
      if (d.type === 'onPlayerError' || d.type === 'onError') say('error', d.value && d.value.errorCode === 3002 ? 'Press play on the clip to start it.' : 'TikTok could not play this clip here.');
    } else if (e.origin === 'https://www.youtube.com') {
      try { d = JSON.parse(d); } catch (x) { return; }
      if (!d) return;
      heard = true;
      if (d.event === 'onReady' || d.event === 'initialDelivery') clipVolume();
      const state = d.event === 'onStateChange' ? d.info : d.info && d.info.playerState;
      if (state === 1 && !playing) { clipVolume(); setPlaying(true); } else if (state === 0 || state === 2) setPlaying(false);
      if (d.info && typeof d.info.currentTime === 'number') tick(d.info.currentTime);
      if (d.event === 'onError') say('error', 'This channel blocks playback on other sites.');
    }
  }
  const hello = () => { if (clip.p === 'yt') post(JSON.stringify({ event: 'listening', id: 1, channel: 'widget' }), 'https://www.youtube.com'); };
  addEventListener('message', hear); frame.addEventListener('load', hello);
  // Instagram reports nothing, and a player may already be running: start the music anyway after a moment.
  const nudge = setTimeout(() => { if (dead || heard) return; hello(); clipVolume(); if (clip.p === 'ig' || music) setPlaying(true); }, 2500);
  const watch = setInterval(() => { if (!frame.isConnected) stop(); }, 700);
  function dropMusic() { if (music) { music.pause(); music.removeAttribute('src'); music.load(); music = null; } if (url) URL.revokeObjectURL(url); url = ''; }
  async function update(p) {
    preset = p; clipVolume();
    if (musicId !== p.musicId) {
      musicId = p.musicId; dropMusic();
      const blob = musicId && await blobs.get(musicId);
      if (dead || musicId !== p.musicId) return;
      if (blob) { dropMusic(); url = URL.createObjectURL(blob); music = new Audio(url); music.loop = true; music.currentTime = p.musicStart; if (playing) start(); }
    }
    if (music) music.volume = preset.musicVol / 100;
  }
  function stop() {
    if (dead) return;
    dead = true; live.delete(session); clearTimeout(nudge); clearInterval(watch); dropMusic();
    removeEventListener('message', hear); frame.removeEventListener('load', hello);
    if (retry) removeEventListener('pointerdown', retry, { capture: true });
    if (quiet && frame.isConnected) { if (clip.p === 'tt') tt('unMute'); if (clip.p === 'yt') { yt('unMute'); yt('setVolume', 100); } }
  }
  const session = {
    update, stop, heard: () => heard,
    pauseClip() { if (clip.p === 'tt') tt('pause'); if (clip.p === 'yt') yt('pauseVideo'); },
    playClip() { if (clip.p === 'tt') tt('play'); if (clip.p === 'yt') yt('playVideo'); if (clip.p === 'ig') setPlaying(true); },
    restart() { last = 0; if (music) music.currentTime = preset.musicStart; if (clip.p === 'tt') tt('seekTo', 0); if (clip.p === 'yt') yt('seekTo', 0, true); session.playClip(); }
  };
  live.add(session); update(preset);
  return session;
}

// ---------------------------------------------------------------- apply() to any player box
const applied = new Map();                                            // box -> undo function
function apply(box, presetId, clip) {
  if (!box) return;
  const undo = applied.get(box);
  if (undo) undo();
  // presetId may also be a preset object (the automatic edit makes one per clip)
  const preset = presetId && (typeof presetId === 'object' ? clean(presetId) : find(presetId)), frame = preset && box.querySelector('iframe:not([data-back])');
  const back = frame && box.querySelector('[data-back]');
  if (!frame) return;
  const p = copy(preset), look = resolve(p.look, p.strength), before = { filter: frame.style.filter, transform: frame.style.transform };
  const over = el('div', { class: 'stu-over', 'aria-hidden': 'true' }), captions = el('div', { class: 'stu-caps' });
  over.append(...cssLayers(look), captions);
  box.classList.add('stu-box');
  const placed = getComputedStyle(box).position === 'static';
  if (placed) box.style.position = 'relative';
  frame.style.filter = cssFilter(look);
  if (p.flip) frame.style.transform = 'scaleX(-1)';
  if (back) back.style.filter = cssFilter(look) + ' blur(22px) brightness(.62)';
  box.append(over);
  let gone = false;
  const paint = () => {
    const w = box.clientWidth, h = box.clientHeight;
    if (gone || !w || !h) return;
    captions.replaceChildren(...p.texts.filter(t => t.text.trim()).map(t => {
      const { canvas, y } = textCanvas(t, w, h, clip, p.fit);
      canvas.style.left = t.x * 100 + '%'; canvas.style.top = y * 100 + '%'; return canvas;
    }));
  };
  const size = new ResizeObserver(paint); size.observe(box); loadFonts().then(paint);
  const sound = p.musicId || p.clipVol < 100 ? embedSound(frame, clip || {}, p) : null;
  applied.set(box, () => {
    gone = true; applied.delete(box); size.disconnect(); over.remove(); if (sound) sound.stop();
    box.classList.remove('stu-box'); if (placed) box.style.position = '';
    frame.style.filter = before.filter; frame.style.transform = before.transform;
  });
}

// ---------------------------------------------------------------- WebGL renderer for files
const VERT = 'attribute vec2 p;varying vec2 v;void main(){v=vec2(p.x*.5+.5,.5-p.y*.5);gl_Position=vec4(p,0.,1.);}';
const BLUR = `precision highp float;varying vec2 v;uniform sampler2D tex;uniform vec2 px;
void main(){vec3 s=vec3(0.);float n=0.;for(int y=-4;y<=4;y++)for(int x=-4;x<=4;x++){float w=exp(-float(x*x+y*y)/9.);s+=texture2D(tex,v+vec2(float(x),float(y))*px).rgb*w;n+=w;}gl_FragColor=vec4(s/n,1.);}`;
const MAIN = `precision highp float;varying vec2 v;uniform sampler2D tex,back;uniform vec2 scale;uniform float flip,vig;
uniform mat3 M[${MAX_STEPS}];uniform float B[${MAX_STEPS}];uniform vec4 T[${MAX_TINTS}];uniform float K[${MAX_TINTS}];
void main(){
  vec2 q=v;if(flip>.5)q.x=1.-q.x;
  vec2 u=(q-.5)*scale+.5;vec3 c;
  if(u.x<0.||u.y<0.||u.x>1.||u.y>1.)c=texture2D(back,vec2(q.x,1.-q.y)).rgb*.45;else c=texture2D(tex,u).rgb;
  for(int i=0;i<${MAX_STEPS};i++)c=clamp(M[i]*c+B[i],0.,1.);
  for(int i=0;i<${MAX_TINTS};i++){vec3 t=T[i].rgb;c=mix(c,K[i]>.5?1.-(1.-c)*(1.-t):c*t,T[i].a);}
  float d=length((v-.5)*2.)/1.41421356;c*=1.-vig*clamp((d-${VIG_START})/(1.-${VIG_START}),0.,1.);
  gl_FragColor=vec4(c,1.);}`;
class Renderer {
  constructor(w, h) {
    this.canvas = document.createElement('canvas'); this.canvas.width = w; this.canvas.height = h;
    this.canvas.addEventListener('webglcontextlost', e => e.preventDefault());
    this.canvas.addEventListener('webglcontextrestored', () => this.setup());
    this.gl = this.canvas.getContext('webgl', { alpha: false, antialias: false, preserveDrawingBuffer: true });
    if (!this.gl) throw new Error('This browser has WebGL turned off, so video files cannot be styled here.');
    this.small = document.createElement('canvas'); this.small.width = 68; this.small.height = 120;
    this.setup();
  }
  setup() {
    const g = this.gl;
    const program = src => {
      const p = g.createProgram();
      for (const [type, code] of [[g.VERTEX_SHADER, VERT], [g.FRAGMENT_SHADER, src]]) { const s = g.createShader(type); g.shaderSource(s, code); g.compileShader(s); g.attachShader(p, s); }
      g.bindAttribLocation(p, 0, 'p'); g.linkProgram(p);
      if (!g.getProgramParameter(p, g.LINK_STATUS) && !g.isContextLost()) throw new Error('The video styler could not start in this browser.');
      return { p, at: name => g.getUniformLocation(p, name) };
    };
    const texture = () => { const t = g.createTexture(); g.bindTexture(g.TEXTURE_2D, t); for (const [k, v] of [[g.TEXTURE_MIN_FILTER, g.LINEAR], [g.TEXTURE_MAG_FILTER, g.LINEAR], [g.TEXTURE_WRAP_S, g.CLAMP_TO_EDGE], [g.TEXTURE_WRAP_T, g.CLAMP_TO_EDGE]]) g.texParameteri(g.TEXTURE_2D, k, v); return t; };
    this.main = program(MAIN); this.blur = program(BLUR); this.video = texture(); this.tiny = texture(); this.back = texture();
    g.texImage2D(g.TEXTURE_2D, 0, g.RGBA, 68, 120, 0, g.RGBA, g.UNSIGNED_BYTE, null);
    this.fbo = g.createFramebuffer(); g.bindFramebuffer(g.FRAMEBUFFER, this.fbo); g.framebufferTexture2D(g.FRAMEBUFFER, g.COLOR_ATTACHMENT0, g.TEXTURE_2D, this.back, 0);
    g.bindBuffer(g.ARRAY_BUFFER, g.createBuffer()); g.bufferData(g.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), g.STATIC_DRAW);
    g.enableVertexAttribArray(0); g.vertexAttribPointer(0, 2, g.FLOAT, false, 0, 0);
  }
  draw(video, preset) {
    const g = this.gl, vw = video.videoWidth, vh = video.videoHeight, W = this.canvas.width, H = this.canvas.height;
    if (!vw || video.readyState < 2 || g.isContextLost()) return false;
    const r = resolve(preset.look, preset.strength), ratio = (vw / vh) / (W / H), fit = preset.fit !== 'fill';
    // scale > 1 on an axis leaves bars there; < 1 crops it
    const scale = fit ? (ratio > 1 ? [1, ratio] : [1 / ratio, 1]) : (ratio > 1 ? [1 / ratio, 1] : [1, ratio]);
    if (fit && Math.abs(ratio - 1) > .005) {                          // blurred, zoomed copy behind the picture
      const s = this.small, k = Math.max(s.width / vw, s.height / vh);
      s.getContext('2d').drawImage(video, (s.width - vw * k) / 2, (s.height - vh * k) / 2, vw * k, vh * k);
      g.activeTexture(g.TEXTURE0); g.bindTexture(g.TEXTURE_2D, this.tiny); g.texImage2D(g.TEXTURE_2D, 0, g.RGBA, g.RGBA, g.UNSIGNED_BYTE, s);
      g.bindFramebuffer(g.FRAMEBUFFER, this.fbo); g.viewport(0, 0, s.width, s.height);
      g.useProgram(this.blur.p); g.uniform1i(this.blur.at('tex'), 0); g.uniform2f(this.blur.at('px'), 1 / s.width, 1 / s.height); g.drawArrays(g.TRIANGLES, 0, 3);
    }
    g.bindFramebuffer(g.FRAMEBUFFER, null); g.viewport(0, 0, W, H); g.useProgram(this.main.p);
    g.activeTexture(g.TEXTURE1); g.bindTexture(g.TEXTURE_2D, this.back);
    g.activeTexture(g.TEXTURE0); g.bindTexture(g.TEXTURE_2D, this.video); g.texImage2D(g.TEXTURE_2D, 0, g.RGBA, g.RGBA, g.UNSIGNED_BYTE, video);
    const M = [], B = [], T = [], K = [];
    for (let i = 0; i < MAX_STEPS; i++) {
      const [m, b] = stepMatrix(...(r.steps[i] || ['none', 1]));
      M.push(m[0], m[3], m[6], m[1], m[4], m[7], m[2], m[5], m[8]); B.push(b);  // GLSL is column-major
    }
    for (let i = 0; i < MAX_TINTS; i++) { const t = r.tints[i]; T.push(...(t ? rgb(t[1]) : [0, 0, 0]), t ? t[2] : 0); K.push(t && t[0] === 'screen' ? 1 : 0); }
    const at = this.main.at;
    g.uniform1i(at('tex'), 0); g.uniform1i(at('back'), 1); g.uniform2f(at('scale'), scale[0], scale[1]); g.uniform1f(at('flip'), preset.flip ? 1 : 0); g.uniform1f(at('vig'), r.vig);
    g.uniformMatrix3fv(at('M[0]'), false, M); g.uniform1fv(at('B[0]'), B); g.uniform4fv(at('T[0]'), T); g.uniform1fv(at('K[0]'), K);
    g.drawArrays(g.TRIANGLES, 0, 3);
    return true;
  }
  free() { const x = this.gl.getExtension('WEBGL_lose_context'); if (x) x.loseContext(); }
}
const once = (target, good, ms, message) => new Promise((ok, no) => {
  const done = fn => arg => { clearTimeout(timer); target.removeEventListener(good, yes); target.removeEventListener('error', bad); fn(arg); };
  const yes = done(ok), bad = done(() => no(new Error(message))), timer = setTimeout(bad, ms);
  target.addEventListener(good, yes); target.addEventListener('error', bad);
});
// Recorded webm files often report an endless length until they are searched to the end.
async function realDuration(v) {
  if (isFinite(v.duration)) return v.duration;
  const found = new Promise(r => { const f = () => { if (isFinite(v.duration)) { v.removeEventListener('durationchange', f); r(); } }; v.addEventListener('durationchange', f); setTimeout(r, 5000); });
  v.currentTime = 1e7; await found; v.currentTime = 0;
  return isFinite(v.duration) ? v.duration : 0;
}

// ---------------------------------------------------------------- export
const OUT_W = 1080, OUT_H = 1920, FPS = 30;
const TYPES = ['video/mp4;codecs="avc1.640028,mp4a.40.2"', 'video/mp4;codecs="avc1.42E028,mp4a.40.2"', 'video/mp4;codecs="avc1.640028,opus"', 'video/mp4', 'video/webm;codecs="vp9,opus"', 'video/webm;codecs="vp8,opus"', 'video/webm'];
const recordType = () => window.MediaRecorder && TYPES.find(t => MediaRecorder.isTypeSupported(t));
/* Plays the file once in real time through the renderer and records it. Must be called
   straight from a click, because Safari only lets the video and audio start there. */
function exportVideo(file, preset, onProgress) {
  const video = document.createElement('video'), url = URL.createObjectURL(file), type = recordType();
  let cancelled = false, finish, raf = 0, recorder = null, gl = null, ctx = null, track = null;
  const stopped = new Promise(r => finish = r);
  const cancel = () => { cancelled = true; finish(); };
  const run = async () => {
    if (!type) throw new Error('This browser cannot record video. Try a current Chrome, Edge, Safari or Firefox.');
    video.playsInline = true; video.preload = 'auto'; video.src = url;
    ctx = new (window.AudioContext || window.webkitAudioContext)();
    const out = ctx.createMediaStreamDestination(), clipGain = ctx.createGain();
    clipGain.gain.value = preset.clipVol / 100; ctx.createMediaElementSource(video).connect(clipGain).connect(out);
    const hush = ctx.createConstantSource(); hush.offset.value = 0; hush.connect(out); hush.start();     // keeps the audio track alive when the clip is silent
    const resumed = ctx.resume(); video.play().catch(() => {});
    if (video.readyState < 2) await once(video, 'loadeddata', 20000, 'That video would not load.');
    await resumed; video.pause();
    const length = await realDuration(video);
    let music = null;
    if (preset.musicId) {
      const blob = await blobs.get(preset.musicId);
      if (!blob) throw new Error('The music for this preset is missing. Upload the MP3 again, or remove it.');
      const buffer = await ctx.decodeAudioData(await blob.arrayBuffer()).catch(() => { throw new Error('That music file could not be read. Try another MP3.'); });
      const gain = ctx.createGain(); gain.gain.value = preset.musicVol / 100;
      music = ctx.createBufferSource(); music.buffer = buffer; music.loop = true; music.connect(gain).connect(out);
    }
    await loadFonts();
    gl = new Renderer(OUT_W, OUT_H);
    const canvas = document.createElement('canvas'); canvas.width = OUT_W; canvas.height = OUT_H;
    const c = canvas.getContext('2d', { alpha: false }), words = document.createElement('canvas');
    words.width = OUT_W; words.height = OUT_H;
    for (const t of preset.texts.filter(t => t.text.trim())) {        // captions do not move, so draw them once
      const w = words.getContext('2d'), L = layout(t, OUT_W);
      w.save(); w.translate(t.x * OUT_W, captionY(t, L, video, preset.fit) * OUT_H); drawText(w, t, L); w.restore();
    }
    const paint = () => { if (gl.draw(video, preset)) { c.drawImage(gl.canvas, 0, 0); c.drawImage(words, 0, 0); } };
    if (video.currentTime > 0) { const s = once(video, 'seeked', 8000, 'That video could not be rewound.'); video.currentTime = 0; await s; }
    if (cancelled) return null;
    paint();
    const stream = canvas.captureStream(FPS); track = stream.getVideoTracks()[0]; out.stream.getAudioTracks().forEach(t => stream.addTrack(t));
    recorder = new MediaRecorder(stream, { mimeType: type, videoBitsPerSecond: 10e6, audioBitsPerSecond: 192e3 });
    const parts = []; recorder.ondataavailable = e => e.data.size && parts.push(e.data);
    recorder.onerror = () => { failure = new Error('Recording stopped unexpectedly. Try a shorter video.'); finish(); };
    let failure = null, lastPaint = 0, started = false;
    const loop = now => {
      raf = requestAnimationFrame(loop);
      if (now - lastPaint < 1000 / FPS - 4) return;
      lastPaint = now; paint(); onProgress(length ? Math.min(1, video.currentTime / length) : 0, video.currentTime, length, document.hidden);
    };
    video.addEventListener('ended', finish); video.addEventListener('error', () => { failure = new Error('The video stopped playing partway through.'); finish(); });
    // A hidden tab stops drawing, so hold everything until it is visible again.
    const hold = () => {
      if (!started || recorder.state === 'inactive') return;
      if (document.hidden) { video.pause(); recorder.pause(); ctx.suspend(); } else { ctx.resume(); recorder.resume(); video.play().catch(() => {}); }
    };
    document.addEventListener('visibilitychange', hold);
    try {
      const playing = once(video, 'playing', 10000, 'The browser would not start the video. Press Export again.');
      video.play().catch(() => {}); await playing;
      if (!cancelled) { recorder.start(1000); if (music) music.start(0, Math.min(preset.musicStart, Math.max(0, music.buffer.duration - 1))); started = true; hold(); raf = requestAnimationFrame(loop); }
      await stopped;
    } finally { document.removeEventListener('visibilitychange', hold); }
    cancelAnimationFrame(raf);
    if (recorder.state !== 'inactive') { const s = new Promise(r => recorder.onstop = r); recorder.stop(); await s; }
    if (failure) throw failure;
    if (cancelled) return null;
    const mime = (recorder.mimeType || type).split(';')[0], blob = new Blob(parts, { type: mime });
    if (!blob.size) throw new Error('Nothing was recorded. Try again with this tab in front.');
    return { blob, ext: mime.includes('mp4') ? 'mp4' : 'webm' };
  };
  const promise = run().finally(() => {
    cancelAnimationFrame(raf); video.pause(); video.removeAttribute('src'); video.load(); URL.revokeObjectURL(url);
    if (track) track.stop(); if (gl) gl.free(); if (ctx) ctx.close();
  }).catch(e => { if (cancelled) return null; throw e; });
  return { promise, cancel };
}

// ---------------------------------------------------------------- Studio state
// Areas the TikTok-style interface covers, as shares of the frame. The overlay is laid out from these too.
const ZONES = [
  { id: 'top', name: 'the top tabs', x: 0, y: 0, w: 1, h: .085 },
  { id: 'rail', name: 'the action buttons', x: .83, y: .42, w: .17, h: .36 },
  { id: 'cap', name: 'the caption', x: 0, y: .79, w: .83, h: .13 },
  { id: 'tabs', name: 'the bottom tab bar', x: 0, y: .92, w: 1, h: .08 }
];
let ui = null, getClips = () => [];
let work = null;                                                      // {preset, base, source, clip, overlay}
let sel = 0, visible = false, held = false;                           // held: stop() was called, wait for a press or a revisit
let stage = null;                                                     // what is loaded in the phone right now
let file = null, exporting = null, exportUrl = '';

function loadWork() {
  const w = store.get('work', null);
  if (w && w.preset) work = { preset: clean(w.preset), base: String(w.base || ''), source: w.source === 'file' ? 'file' : 'clip', clip: w.clip && /^(tt|yt|ig)$/.test(w.clip.p) ? w.clip : null, overlay: w.overlay !== false };
  else work = { preset: copy(BUILT_IN[0]), base: BUILT_IN[0].id, source: 'clip', clip: null, overlay: true };
}
let saveTimer = 0;
const keepWork = () => { clearTimeout(saveTimer); saveTimer = setTimeout(flushWork, 150); };
function flushWork() { clearTimeout(saveTimer); if (work) store.set('work', work); }
addEventListener('pagehide', flushWork);
const body = p => JSON.stringify(Object.assign({}, p, { id: '', name: '' }));
const dirty = () => { const b = find(work.base); return !b || body(b) !== body(work.preset); };
const own = () => saved.find(p => p.id === work.base);

// Call after any change to the draft preset.
function changed(what) {
  keepWork(); paintStage(what); drawState();
}

// ---------------------------------------------------------------- Studio UI
function mount(root, options) {
  if (ui || !root) return;
  if (options && options.getClips) getClips = options.getClips;
  if (!work) loadWork();
  ui = { root };
  const button = (text, onclick, cls, more) => el('button', Object.assign({ type: 'button', class: 'stu-btn' + (cls ? ' ' + cls : ''), text, onclick }, more));
  const range = (label, min, max, get, set, unit) => {
    const out = el('output', {}), input = el('input', { type: 'range', min, max, step: 1, 'aria-label': label });
    const sync = () => { input.value = get(); out.textContent = Math.round(get()) + (unit || ''); };
    input.addEventListener('input', () => { set(+input.value); sync(); });
    return { node: el('label', { class: 'stu-range' }, el('span', {}, label, out), input), sync, input };
  };
  const segments = (label, choices, get, set) => {
    const g = el('div', { class: 'stu-seg', role: 'group', 'aria-label': label });
    choices.forEach(([v, name]) => g.append(el('button', { type: 'button', text: name, 'data-v': v, onclick: () => { set(v); sync(); } })));
    const sync = () => [...g.children].forEach(b => b.setAttribute('aria-pressed', String(b.dataset.v === String(get()))));
    return { node: g, sync };
  };
  Object.assign(ui, { button, range, segments });
  const section = (title, ...kids) => el('section', { class: 'stu-sec' }, el('h2', { text: title }), ...kids);

  // --- phone
  ui.media = el('div', { class: 'stu-media' });
  ui.tints = el('div', { class: 'stu-tints' });
  ui.caps = el('div', { class: 'stu-caps' });
  ui.guide = el('i', { class: 'stu-guide', hidden: true });
  ui.app = appOverlay();
  ui.start = button('Play preview', () => { held = false; loadStage(); }, 'stu-hit stu-start', { hidden: true });
  ui.phone = el('div', { class: 'stu-phone' }, ui.media, ui.tints, ui.caps, ui.guide, ui.app, ui.start);
  ui.play = button('Pause', togglePlay, '', {});
  ui.again = button('Restart', () => { if (stage) stage.restart(); });
  ui.overlay = button('App layout', () => { work.overlay = !work.overlay; keepWork(); drawState(); }, '', { title: 'Show where a TikTok-style app covers the video' });
  ui.note = el('p', { class: 'stu-note', role: 'status' });
  ui.warn = el('div', { class: 'stu-warn', role: 'status' });
  const left = el('div', { class: 'stu-left' }, ui.phone, el('div', { class: 'stu-transport' }, ui.play, ui.again, ui.overlay));

  // --- source
  ui.source = segments('What to style', [['clip', 'Dashboard clip'], ['file', 'Your own video']], () => work.source, v => { if (v === work.source) return; work.source = v; held = false; keepWork(); drawSource(); loadStage(); });
  ui.now = el('p', { class: 'stu-now' });
  ui.search = el('input', { type: 'search', class: 'stu-in', placeholder: 'Search Goku, Gojo, a page…', autocomplete: 'off', oninput: drawClips, onfocus: drawClips });
  ui.clips = el('div', { class: 'stu-clips', role: 'group', 'aria-label': 'Clips' });
  ui.clipPane = el('div', {}, ui.now, el('label', { class: 'stu-field' }, el('span', { text: 'Find a clip' }), ui.search), ui.clips);
  ui.fileIn = el('input', { type: 'file', accept: 'video/*', class: 'stu-file', onchange: e => { if (e.target.files[0]) takeVideo(e.target.files[0]); e.target.value = ''; } });
  ui.fileName = el('b', {});
  ui.drop = el('label', { class: 'stu-drop' }, ui.fileIn, ui.fileName, el('span', { text: 'Choose a video, or drop one here. It stays in this browser.' }));
  ui.fileGone = button('Remove video', () => { setFile(null); blobs.del('file'); store.set('file', ''); loadStage(); });
  ui.filePane = el('div', {}, ui.drop, ui.fileGone);
  for (const zone of [ui.drop, ui.phone]) {
    zone.addEventListener('dragover', e => { e.preventDefault(); ui.drop.classList.add('stu-over-it'); });
    zone.addEventListener('dragleave', () => ui.drop.classList.remove('stu-over-it'));
    zone.addEventListener('drop', e => { e.preventDefault(); ui.drop.classList.remove('stu-over-it'); const f = e.dataTransfer.files[0]; if (f) takeVideo(f); });
  }

  // --- presets
  ui.presets = el('div', { class: 'stu-chips', role: 'group', 'aria-label': 'Presets' });

  // --- looks
  ui.looks = el('div', { class: 'stu-looks', role: 'group', 'aria-label': 'Looks' });
  LOOKS.forEach(l => {
    const r = resolve(l.id, 100), pic = el('i', { class: 'stu-pic' }); pic.style.filter = cssFilter(r);
    ui.looks.append(el('button', { type: 'button', class: 'stu-look', 'data-v': l.id, onclick: () => { work.preset.look = l.id; if (!work.preset.strength) work.preset.strength = 100; changed('look'); } },
      el('span', { class: 'stu-sw' }, pic, ...cssLayers(r)), el('span', { text: l.name })));
  });
  ui.strength = range('Strength', 0, 100, () => work.preset.strength, v => { work.preset.strength = v; changed('look'); }, '%');

  // --- frame
  ui.flip = el('input', { type: 'checkbox', onchange: e => { work.preset.flip = e.target.checked; changed('look'); } });
  ui.fit = segments('Wide videos', [['fit', 'Fit whole picture'], ['fill', 'Fill the screen']], () => work.preset.fit, v => { work.preset.fit = v; changed('look'); });

  // --- texts
  ui.texts = el('div', { class: 'stu-texts' });
  ui.addText = button('Add text', () => {
    if (work.preset.texts.length >= MAX_TEXTS) return;
    work.preset.texts.push(caption('Your text', .5, Math.min(.7, .2 + work.preset.texts.length * .12), 9, 'outline', '#ffffff')); sel = work.preset.texts.length - 1;
    drawTexts(); changed('text'); const box = ui.texts.children[sel].querySelector('textarea'); box.focus(); box.select();
  });

  // --- sound
  ui.musicIn = el('input', { type: 'file', accept: '.mp3,audio/mpeg,audio/*', class: 'stu-file', onchange: e => { if (e.target.files[0]) takeMusic(e.target.files[0]); e.target.value = ''; } });
  ui.musicName = el('b', {});
  ui.musicOff = button('Remove music', () => { work.preset.musicId = null; work.preset.musicName = ''; changed('sound'); });
  ui.musicVol = range('Music volume', 0, 100, () => work.preset.musicVol, v => { work.preset.musicVol = v; changed('sound'); }, '%');
  ui.clipVol = range('Clip volume', 0, 100, () => work.preset.clipVol, v => { work.preset.clipVol = v; changed('sound'); }, '%');
  ui.soundNote = el('p', { class: 'stu-dim' });

  // --- save
  ui.name = el('input', { type: 'text', class: 'stu-in', maxlength: 40, autocomplete: 'off', placeholder: 'Name this preset' });
  ui.dirty = el('p', { class: 'stu-dim', role: 'status' });
  ui.save = button('Save preset', saveNew, 'stu-hit');
  ui.update = button('Update', () => { const p = own(); if (!p) return; const old = copy(p), mine = p.id; Object.assign(p, copy(work.preset), { id: p.id, name: p.name }); wrote(`Updated ${p.name}.`, () => { const q = saved.find(s => s.id === mine); if (q) Object.assign(q, old); }); });
  ui.rename = button('Rename', () => { const p = own(), name = ui.name.value.trim(); if (!p) return; if (!name) { ui.name.focus(); return toast('Type a name first.'); } const old = p.name; p.name = name; wrote(`Renamed to ${name}.`, () => { p.name = old; ui.name.value = old; }); });
  ui.del = button('Delete', () => { const i = saved.indexOf(own()); if (i < 0) return; const [p] = saved.splice(i, 1); wrote(`Deleted ${p.name}.`, () => { saved.splice(i, 0, p); work.base = p.id; ui.name.value = p.name; }); ui.name.value = ''; });

  // --- export
  ui.export = button('Export video', startExport, 'stu-hit');
  ui.cancel = button('Cancel', () => exporting && exporting.cancel(), '', { hidden: true });
  ui.bar = el('progress', { max: 100, value: 0, 'aria-label': 'Export progress', hidden: true });
  ui.exportNote = el('p', { class: 'stu-dim', role: 'status' });
  ui.done = el('a', { class: 'stu-btn stu-hit', hidden: true });

  root.append(el('div', { class: 'stu' }, left, el('div', { class: 'stu-right' }, ui.note, ui.warn,
    section('Clip', ui.source.node, ui.clipPane, ui.filePane),
    section('Presets', ui.presets),
    section('Look', ui.looks, ui.strength.node),
    section('Frame', el('label', { class: 'stu-check' }, ui.flip, 'Flip left to right (text stays readable)'), ui.fit.node),
    section('Text', ui.texts, ui.addText),
    section('Sound', el('label', { class: 'stu-drop' }, ui.musicIn, ui.musicName, el('span', { text: 'Upload an MP3. It loops and stops with the clip.' })), ui.musicOff, ui.musicVol.node, ui.clipVol.node, ui.soundNote),
    section('Save', el('label', { class: 'stu-field' }, el('span', { text: 'Preset name' }), ui.name), el('div', { class: 'stu-row' }, ui.save, ui.update, ui.rename, ui.del), ui.dirty),
    section('Export', el('p', { text: 'Export works with video files you own or have permission to use. Dashboard clips are preview only.' }), el('div', { class: 'stu-row' }, ui.export, ui.cancel), ui.bar, ui.exportNote, ui.done)
  )));
  ui.toast = el('div', { class: 'stu-toast', role: 'status', hidden: true }); root.append(ui.toast);
  root.style.setProperty('--stu-scene', `url(${scene()})`);

  if (own()) ui.name.value = own().name;
  drawPresets(); drawTexts(); drawSource(); drawState();
  loadFonts().then(paintCaptions);
  new ResizeObserver(() => { sizeStage(); paintCaptions(); }).observe(ui.phone);
  // Load when shown, tear down when the host hides the Studio.
  new IntersectionObserver(e => {
    const on = e[e.length - 1].isIntersecting;
    if (on === visible) return;
    visible = on;
    if (on) { held = false; loadStage(); } else if (!root.offsetParent && !root.getClientRects().length) closeStage();
  }).observe(root);
  blobs.get('file').then(f => { if (f && !file) { setFile(f, store.get('file', 'Your video')); if (work.source === 'file') loadStage(); } });
  tidyMusic();
}

let toastTimer = 0;
function toast(message, undo) {
  if (!ui) return;
  ui.toast.replaceChildren(el('span', { text: message }), undo ? el('button', { type: 'button', text: 'Undo', onclick: () => { ui.toast.hidden = true; undo(); } }) : '');
  ui.toast.hidden = false; clearTimeout(toastTimer); toastTimer = setTimeout(() => ui.toast.hidden = true, 8000);
}
function wrote(message, undo) {
  const ok = writeSaved(); keepWork(); drawPresets(); drawState();
  toast(ok ? message : 'This browser is blocking storage, so presets will be lost when you close the page.', undo && (() => { undo(); writeSaved(); keepWork(); drawPresets(); drawState(); }));
}
function saveNew() {
  const name = ui.name.value.trim();
  if (!name) { ui.name.focus(); return toast('Give the preset a name first.'); }
  const before = work.base, p = Object.assign(copy(work.preset), { id: 'u-' + Date.now().toString(36) + Math.random().toString(36).slice(2, 6), name });
  saved.unshift(p); work.base = p.id;
  wrote(`Saved ${name}. You can use it on any clip.`, () => { saved = saved.filter(s => s.id !== p.id); work.base = before; });
}
function choosePreset(id) {
  const p = find(id); if (!p) return;
  const before = { preset: work.preset, base: work.base }, lost = dirty();
  work.preset = copy(p); work.base = id; sel = 0; ui.name.value = own() ? p.name : '';
  drawTexts(); changed();
  if (lost) toast(`${p.name} is on. Your unsaved changes were replaced.`, () => { Object.assign(work, before); drawTexts(); changed(); });
}
function drawPresets() {
  ui.presets.replaceChildren(...all().map(p => el('button', { type: 'button', class: 'stu-chip', 'data-v': p.id, text: p.name, onclick: () => choosePreset(p.id) })));
  drawState();
}
// Everything that reflects state without rebuilding controls.
function drawState() {
  if (!ui) return;
  const p = work.preset, mine = own(), d = dirty(), press = (box, v) => [...box.children].forEach(b => b.setAttribute('aria-pressed', String(b.dataset.v === v)));
  press(ui.presets, work.base); press(ui.looks, p.look);
  ui.strength.sync(); ui.strength.input.disabled = p.look === 'none'; ui.flip.checked = p.flip; ui.fit.sync(); ui.source.sync(); ui.musicVol.sync(); ui.clipVol.sync();
  ui.musicName.textContent = p.musicId ? p.musicName || 'Music added' : 'Add background music'; ui.musicOff.hidden = !p.musicId; ui.musicVol.node.hidden = !p.musicId;
  const c = work.source === 'clip' && work.clip && work.clip.p;
  ui.soundNote.textContent = c === 'tt' ? 'TikTok previews can only be on or off: below 50% the clip is muted.' : c === 'ig' ? 'Instagram previews ignore clip volume. Use the sound button in the clip.' : '';
  ui.update.hidden = ui.rename.hidden = ui.del.hidden = !mine; ui.update.disabled = !d; ui.save.textContent = mine ? 'Save as new' : 'Save preset';
  const base = find(work.base);
  ui.dirty.textContent = !d ? (base ? `Using ${base.name}.` : '') : base ? `Changed from ${base.name}, not saved yet.` : 'Not saved yet.';
  ui.app.hidden = !work.overlay; ui.overlay.setAttribute('aria-pressed', String(work.overlay));
  ui.export.disabled = !!exporting || work.source !== 'file' || !file;
  ui.addText.disabled = p.texts.length >= MAX_TEXTS;
  if (!exporting && !ui.exportNote.dataset.keep) ui.exportNote.textContent = work.source !== 'file' || !file ? 'Choose “Your own video” above to export.' : 'Takes as long as the video plays. Keep this tab in front.';
  drawWarnings();
}

// ---------------------------------------------------------------- captions in the Studio
function paintCaptions() {
  if (!ui) return;
  const w = ui.phone.clientWidth, h = ui.phone.clientHeight, focused = document.activeElement && document.activeElement.dataset && document.activeElement.classList.contains('stu-cap') ? +document.activeElement.dataset.i : -1;
  if (!w) return;
  ui.boxes = [];
  ui.caps.replaceChildren(...work.preset.texts.map((t, i) => {
    const r = textCanvas(t, w, h, work.source === 'file' ? stage?.video : work.clip, work.preset.fit); ui.boxes[i] = r;
    const n = el('div', { class: 'stu-cap', tabindex: 0, role: 'group', 'data-i': i, 'aria-label': `Text: ${t.text}. Drag, or use the arrow keys, to move it.` }, r.canvas);
    n.style.left = t.x * 100 + '%'; n.style.top = r.y * 100 + '%';
    n.classList.toggle('stu-sel', i === sel); n.hidden = !t.text.trim();
    n.addEventListener('pointerdown', e => dragText(e, n, i)); n.addEventListener('focus', () => selectText(i));
    n.addEventListener('keydown', e => {
      const d = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[e.key]; if (!d) return;
      e.preventDefault(); const k = e.shiftKey ? .05 : .01; moveText(n, i, t.x + d[0] * k, r.y + d[1] * k);
    });
    return n;
  }));
  if (focused >= 0 && ui.caps.children[focused]) ui.caps.children[focused].focus({ preventScroll: true });
  drawWarnings();
}
function moveText(node, i, x, y) {
  const t = work.preset.texts[i]; t.x = Math.round(clamp(x, 0, 1) * 1000) / 1000; t.y = Math.round(clamp(y, 0, 1) * 1000) / 1000;
  t.followPicture = false;
  if (ui.boxes[i]) ui.boxes[i].y = t.y;
  if (node) { node.style.left = t.x * 100 + '%'; node.style.top = t.y * 100 + '%'; }
  keepWork(); drawState();
}
function dragText(e, node, i) {
  if (e.button) return;
  e.preventDefault(); node.focus({ preventScroll: true }); selectText(i); node.setPointerCapture(e.pointerId);
  ui.media.style.pointerEvents = 'none';                              // or the player underneath swallows the drag
  const box = ui.phone.getBoundingClientRect(), t = work.preset.texts[i], dx = t.x - (e.clientX - box.left) / box.width, dy = ui.boxes[i].y - (e.clientY - box.top) / box.height;
  const move = m => {
    let x = (m.clientX - box.left) / box.width + dx; const y = (m.clientY - box.top) / box.height + dy, snap = Math.abs(x - .5) < .02;
    if (snap) x = .5; ui.guide.hidden = !snap; moveText(node, i, x, y);
  };
  const end = () => { ui.guide.hidden = true; ui.media.style.pointerEvents = ''; node.removeEventListener('pointermove', move); node.removeEventListener('pointerup', end); node.removeEventListener('pointercancel', end); };
  node.addEventListener('pointermove', move); node.addEventListener('pointerup', end); node.addEventListener('pointercancel', end);
}
function selectText(i) {
  sel = i;
  [...ui.caps.children].forEach((n, k) => n.classList.toggle('stu-sel', k === i));
  [...ui.texts.children].forEach((n, k) => { n.classList.toggle('stu-sel', k === i); n.lastElementChild.hidden = k !== i; });
}
function drawTexts() {
  sel = Math.min(sel, Math.max(0, work.preset.texts.length - 1));
  ui.texts.replaceChildren(...work.preset.texts.map((t, i) => {
    const update = () => { changed('text'); };
    const area = el('textarea', { rows: 2, maxlength: 200, class: 'stu-in', oninput: e => { t.text = e.target.value; update(); }, onfocus: () => selectText(i) }); area.value = t.text;
    const style = ui.segments('Text style', TEXT_STYLES, () => t.style, v => { t.style = v; update(); }); style.sync();
    const size = ui.range('Size', 4, 20, () => t.size, v => { t.size = v; update(); }); size.sync();
    const custom = el('input', { type: 'color', 'aria-label': 'Custom colour', title: 'Custom colour', oninput: e => { t.color = colour(e.target.value); dots(); update(); } });
    const row = el('div', { class: 'stu-dots', role: 'group', 'aria-label': 'Colour' });
    TEXT_COLOURS.forEach(([c, name]) => { const b = el('button', { type: 'button', 'aria-label': name, title: name, 'data-v': c, onclick: () => { t.color = c; dots(); update(); } }); b.style.setProperty('--c', c); row.append(b); });
    row.append(custom);
    const dots = () => { custom.value = t.color; [...row.children].forEach(b => b.dataset.v && b.setAttribute('aria-pressed', String(b.dataset.v === t.color))); }; dots();
    const place = el('div', { class: 'stu-seg', role: 'group', 'aria-label': 'Move text' }, ...[['Top', .16], ['Middle', .5], ['Bottom', .72]].map(([n, y]) => el('button', { type: 'button', text: n, onclick: () => moveText(ui.caps.children[i], i, .5, y) })));
    const remove = ui.button('Remove', () => { const at = work.preset.texts.indexOf(t); work.preset.texts.splice(at, 1); drawTexts(); changed('text'); toast('Text removed.', () => { work.preset.texts.splice(at, 0, t); drawTexts(); changed('text'); }); ui.addText.focus({ preventScroll: true }); });
    return el('div', { class: 'stu-text' + (i === sel ? ' stu-sel' : '') }, el('label', { class: 'stu-field' }, el('span', { text: 'Text ' + (i + 1) }), area), el('div', { class: 'stu-more', hidden: i !== sel }, style.node, size.node, row, place, remove));
  }));
}
function covered(t, box) {
  const x0 = t.x - box.w / 2, x1 = t.x + box.w / 2, y0 = t.y - box.h / 2, y1 = t.y + box.h / 2;
  return ZONES.filter(z => Math.min(x1, z.x + z.w) - Math.max(x0, z.x) > .012 && Math.min(y1, z.y + z.h) - Math.max(y0, z.y) > .006);
}
function drawWarnings() {
  const bad = new Set(), lines = [];
  work.preset.texts.forEach((t, i) => {
    const b = ui.boxes && ui.boxes[i], hit = b && t.text.trim() ? covered({ x: t.x, y: b.y }, b) : [];
    if (!hit.length) return;
    hit.forEach(z => bad.add(z.id));
    const short = t.text.trim().replace(/\s+/g, ' ');
    lines.push([`“${short.length > 24 ? short.slice(0, 23) + '…' : short}” sits behind ${hit.map(z => z.name).join(' and ')} on a phone.`, i]);
  });
  for (const z of ZONES) ui.app.querySelector('.stu-z-' + z.id).classList.toggle('stu-bad', bad.has(z.id));
  const key = JSON.stringify(lines);
  if (ui.warn.dataset.key === key) return;                            // do not re-announce while dragging
  ui.warn.dataset.key = key;
  ui.warn.replaceChildren(...lines.map(([s, i]) => el('p', {}, el('span', { text: s }), ui.button('Move it clear', () => moveClear(i)))));
}
function moveClear(i) {
  const t = work.preset.texts[i], b = ui.boxes[i], top = ZONES[0].h + b.h / 2 + .015, bottom = ZONES[2].y - b.h / 2 - .015;
  const y = clamp(b.y, top, Math.max(top, bottom)), spots = [];
  for (let k = 0; k <= 60; k++) for (const x of [t.x, .5, ZONES[1].x - b.w / 2 - .02]) spots.push([x, top + (bottom - top) * k / 60]);
  const good = spots.filter(([x, yy]) => x - b.w / 2 > -.02 && !covered({ x, y: yy }, b).length).sort((p, q) => Math.hypot(p[0] - t.x, p[1] - y) - Math.hypot(q[0] - t.x, q[1] - y))[0];
  if (good) moveText(ui.caps.children[i], i, good[0], good[1]); else toast('This text is too big to clear the buttons. Make it smaller.');
}
function appOverlay() {
  const zone = (id, ...kids) => { const z = ZONES.find(q => q.id === id), n = el('div', { class: 'stu-zone stu-z-' + id }, ...kids); n.style.cssText = `left:${z.x * 100}%;top:${z.y * 100}%;width:${z.w * 100}%;height:${z.h * 100}%`; return n; };
  const act = (name, label) => el('span', {}, icon(name), label);
  return el('div', { class: 'stu-app', 'aria-hidden': 'true' },
    zone('top', el('span', { text: 'Following' }), el('b', { text: 'For you' })),
    zone('rail', el('i', { class: 'stu-face' }), act('heart', '84K'), act('talk', '1.2K'), act('keep', '9K'), act('send', 'Share')),
    zone('cap', el('b', { text: '@yourpage' }), el('span', { text: 'Your caption goes here, with a few tags #anime #fight' }), el('span', { class: 'stu-tune' }, icon('note'), 'Original sound')),
    zone('tabs', act('home', 'Home'), act('find', 'Explore'), act('plus', ''), act('mail', 'Inbox'), act('user', 'You')));
}

// ---------------------------------------------------------------- source picking
const clipKey = c => c.p + c.id;
const poster = c => new URL(`t/${encodeURIComponent(clipKey(c))}.webp`, document.baseURI).href;   // the site may live in a subfolder
function drawSource() {
  if (!ui) return;
  ui.source.sync(); ui.clipPane.hidden = work.source !== 'clip'; ui.filePane.hidden = work.source !== 'file';
  ui.fileName.textContent = file ? file.label : 'Add your video'; ui.fileGone.hidden = !file;
  const c = work.clip; ui.now.textContent = c ? `${c.t} · @${c.by} on ${PLATFORM[c.p]}` : 'No clip chosen yet.';
  ui.root.style.setProperty('--stu-pic', work.source === 'clip' && c ? `url("${poster(c)}")` : work.source === 'file' && file && file.still ? `url("${file.still}")` : 'none');
  drawClips(); drawState();
}
function drawClips() {
  if (!ui || work.source !== 'clip') return;
  const words = ui.search.value.toLowerCase().split(/\s+/).filter(Boolean), list = (getClips() || []).filter(c => { const t = `${c.t} ${c.by} ${c.n}`.toLowerCase(); return words.every(w => t.includes(w)); });
  ui.clips.replaceChildren(...list.slice(0, 40).map(c => {
    const pic = el('img', { src: poster(c), alt: '', loading: 'lazy', decoding: 'async' }); pic.addEventListener('error', () => pic.style.visibility = 'hidden');
    return el('button', { type: 'button', 'aria-pressed': String(!!work.clip && clipKey(work.clip) === clipKey(c)), onclick: () => open(c) }, pic, el('span', {}, el('b', { text: c.t }), el('small', { text: `@${c.by} · ${PLATFORM[c.p]}${c.s ? ' · ' + clock(c.s) : ''}` })));
  }));
  if (!list.length) ui.clips.append(el('p', { class: 'stu-dim', text: words.length ? 'No clips match. Try fewer words.' : 'Clips are still loading.' }));
  else if (list.length > 40) ui.clips.append(el('p', { class: 'stu-dim', text: `${list.length - 40} more. Search to narrow it down.` }));
}
function open(clip) {
  if (!clip || !/^(tt|yt|ig)$/.test(clip.p)) return;
  if (!work) loadWork();
  if (exporting) return toast('Wait for the export to finish, or cancel it.');
  work.clip = { p: clip.p, id: String(clip.id), t: String(clip.t || ''), by: String(clip.by || ''), n: String(clip.n || ''), w: clip.w ? 1 : 0, s: +clip.s || 0 };
  work.source = 'clip'; held = false; keepWork();
  if (!ui) return;
  [...ui.clips.children].forEach(b => b.setAttribute && b.tagName === 'BUTTON' && b.setAttribute('aria-pressed', 'false'));
  const at = ui.clips.scrollTop; drawSource(); ui.clips.scrollTop = at;
  if (visible) loadStage();
}
function setFile(blob, label) {
  if (file && file.still) URL.revokeObjectURL(file.still);
  file = blob ? { blob, label: label || blob.name || 'Your video', still: '' } : null;
  if (ui) { ui.exportNote.dataset.keep = ''; ui.done.hidden = true; drawSource(); }
}
function takeVideo(f) {
  if (exporting) return toast('Wait for the export to finish, or cancel it.');
  if (!/^video\//.test(f.type) && !/\.(mp4|mov|m4v|webm|mkv)$/i.test(f.name)) return toast('That is not a video file. Try an MP4, MOV or WebM.');
  work.source = 'file'; held = false; setFile(f); keepWork(); loadStage(); store.set('file', f.name);
  if (f.size < 300e6) blobs.set('file', f).then(() => memory.delete('file')); else blobs.del('file');
}
async function takeMusic(f) {
  const url = URL.createObjectURL(f), probe = new Audio(); probe.preload = 'metadata'; probe.src = url;
  try { await once(probe, 'loadedmetadata', 8000, 'bad'); } catch (e) { return toast('That file would not play as music. Try an MP3.'); } finally { URL.revokeObjectURL(url); }
  const id = 'music-' + Date.now().toString(36) + Math.random().toString(36).slice(2, 6), kept = await blobs.set(id, f);
  work.preset.musicId = id; work.preset.musicName = f.name.slice(0, 120);
  changed('sound');
  toast(kept ? `${work.preset.musicName} added. Clip volume is ${work.preset.clipVol}%.` : 'Music added, but this browser will not keep it after a reload.');
}
// Forget MP3s that no preset uses any more.
async function tidyMusic() {
  const used = new Set(saved.concat(work.preset).map(p => p.musicId));
  for (const k of await blobs.keys()) if (String(k).startsWith('music-') && !used.has(k) && !memory.has(k)) blobs.del(k);
}

// ---------------------------------------------------------------- the phone's contents
function closeStage() {
  if (stage) { const s = stage; stage = null; s.close(); }
  if (ui) { ui.media.replaceChildren(); ui.play.textContent = 'Play'; }
}
function note(message) { ui.note.textContent = message || ''; }
function loadStage() {
  if (!ui) return;
  closeStage(); note(''); ui.start.hidden = true; ui.play.hidden = ui.again.hidden = false;
  ui.phone.classList.toggle('stu-empty', false);
  if (!visible) return;
  if (held) { ui.start.hidden = false; return; }
  if (work.source === 'file') { if (file) stage = fileStage(); else { ui.phone.classList.add('stu-empty'); note('Add a video file to see it here.'); } } else {
    if (!work.clip) {
      const first = (getClips() || [])[0];
      if (!first) { setTimeout(() => { if (visible && !stage && !held && !work.clip && work.source === 'clip') loadStage(); }, 600); return; }
      return open(first);
    }
    if (!ui.clips.querySelector('button')) drawClips();
    stage = embedStage(work.clip);
  }
  paintStage(); paintCaptions();
}
function togglePlay() {
  if (!stage) { held = false; return loadStage(); }
  if (stage.playing) stage.pause(); else stage.play();
}
const setPlaying = (s, on) => { s.playing = on; if (stage === s || !stage) ui.play.textContent = on ? 'Pause' : 'Play'; };
function embedSrc(c) {
  const i = encodeURIComponent(c.id);
  return c.p === 'tt' ? `https://www.tiktok.com/player/v1/${i}?autoplay=1&loop=1&rel=0&music_info=0&description=0`
    : c.p === 'yt' ? `https://www.youtube.com/embed/${i}?autoplay=1&playsinline=1&rel=0&enablejsapi=1&loop=1&playlist=${i}&origin=${encodeURIComponent(location.origin)}`
      : `https://www.instagram.com/reel/${i}/embed/`;
}
function embedStage(clip) {
  const frame = el('iframe', { src: embedSrc(clip), title: clip.t || 'Clip preview', allow: 'autoplay; encrypted-media; fullscreen', allowfullscreen: true, referrerpolicy: 'strict-origin-when-cross-origin' });
  const back = el('i', { class: 'stu-back' });
  const s = { clip, frame, back, playing: false };
  ui.media.append(back, frame);
  const sound = embedSound(frame, clip, work.preset, (what, value) => {
    if (stage && stage !== s) return;
    if (what === 'playing') setPlaying(s, value);
    if (what === 'music') note(value ? '' : 'Tap anywhere on the page to start the music.');
    if (what === 'error') note(value);
  });
  const ig = clip.p === 'ig';
  // A player that never answers gets one reload; one that is ready but idle gets a play message.
  const checks = ig ? [] : [
    setTimeout(() => { if (!sound.heard()) frame.src = embedSrc(clip); }, 6000),
    setTimeout(() => { if (!s.playing && !s.paused) sound.playClip(); }, 5000),
    setTimeout(() => { if (!s.playing && !s.paused) sound.playClip(); }, 11000),
    setTimeout(() => { if (!sound.heard()) note('This clip is not loading. Press Restart to try again, or pick another clip.'); }, 16000)
  ];
  if (ig) note('Instagram shows its own frame around the clip. Press play inside it.');
  ui.play.hidden = ui.again.hidden = ig;
  return Object.assign(s, { sound: () => sound.update(work.preset), play: () => { s.paused = false; sound.playClip(); }, pause: () => { s.paused = true; sound.pauseClip(); }, restart: () => { s.paused = false; if (sound.heard()) sound.restart(); else loadStage(); },
    close() { checks.forEach(clearTimeout); sound.stop(); frame.remove(); } });
}
// Embeds need about 340px to lay out properly, so small phones show them scaled down.
function sizeStage() {
  if (!stage || !stage.frame) return;
  const w = ui.phone.clientWidth, h = ui.phone.clientHeight, wide = stage.clip.w && stage.clip.p !== 'ig', fill = work.preset.fit === 'fill';
  if (!w) return;
  const bw = wide && fill ? h * 16 / 9 : w, bh = wide && !fill ? w * 9 / 16 : h, k = Math.min(1, Math.min(bw, w) / 340);
  Object.assign(stage.frame.style, { width: bw / k + 'px', height: bh / k + 'px', left: '50%', top: '50%', transform: `translate(-50%,-50%) scale(${(work.preset.flip ? -1 : 1) * k},${k})` });
}
function paintStage(what) {
  if (!ui) return;
  const p = work.preset, r = resolve(p.look, p.strength), f = cssFilter(r);
  if (what !== 'sound' && what !== 'text') {
    const css = !stage || !!stage.frame;                              // files are coloured by WebGL instead
    ui.tints.replaceChildren(...(css ? cssLayers(r) : []));
    ui.phone.style.setProperty('--stu-f', f || 'brightness(1)'); ui.phone.style.setProperty('--stu-flip', p.flip ? -1 : 1);
    if (stage && stage.frame) { stage.frame.style.filter = f; sizeStage(); }
  }
  if (!what || what === 'text' || what === 'look') paintCaptions();
  if (stage && (!what || what === 'sound')) stage.sound();
  if (stage && stage.dirty !== undefined) stage.dirty = true;
}
function fileStage() {
  const video = document.createElement('video'), url = URL.createObjectURL(file.blob), mine = file, s = { video, playing: false, dirty: true };
  let gl, raf = 0, music = null, musicUrl = '', musicId = null, closed = false, last = 0, seen = -1;
  try { gl = new Renderer(540, 960); } catch (e) { note(e.message); URL.revokeObjectURL(url); return null; }
  video.playsInline = true; video.loop = true; video.src = url; video.className = 'stu-hidden';
  gl.canvas.setAttribute('role', 'img'); gl.canvas.setAttribute('aria-label', 'Your video with the preset on');
  ui.media.append(gl.canvas, video);
  const loop = () => {
    raf = requestAnimationFrame(loop);
    const t = video.currentTime;
    if (t < last - .5 && music) music.currentTime = 0;
    last = t;
    if (t !== seen || s.dirty) if (gl.draw(video, work.preset)) { seen = t; s.dirty = false; }
  };
  const go = () => video.play().then(() => { if (music && !closed) music.play().catch(() => {}); }).catch(() => { if (!closed) note('Press Play to start your video.'); });
  video.addEventListener('play', () => setPlaying(s, true)); video.addEventListener('pause', () => { setPlaying(s, false); if (music) music.pause(); });
  video.addEventListener('error', () => { if (!closed) note('This browser cannot play that video. Try an MP4 (H.264) or WebM.'); });
  video.addEventListener('loadeddata', () => {
    if (stage === s) paintCaptions();
    if (mine.still) return;                                           // a small still for the look swatches
    const c = document.createElement('canvas'), k = 240 / Math.max(video.videoWidth, video.videoHeight); c.width = video.videoWidth * k; c.height = video.videoHeight * k;
    c.getContext('2d').drawImage(video, 0, 0, c.width, c.height); c.toBlob(b => { if (b && file === mine) { mine.still = URL.createObjectURL(b); ui.root.style.setProperty('--stu-pic', `url("${mine.still}")`); } }, 'image/jpeg', .8);
  }, { once: true });
  const dropMusic = () => { if (music) { music.pause(); music.removeAttribute('src'); music = null; } if (musicUrl) URL.revokeObjectURL(musicUrl); musicUrl = ''; };
  async function sound() {
    const p = work.preset; video.volume = p.clipVol / 100;
    if (musicId !== p.musicId) {
      musicId = p.musicId; dropMusic(); const b = musicId && await blobs.get(musicId);
      if (closed || musicId !== work.preset.musicId) return;
      if (b) { dropMusic(); musicUrl = URL.createObjectURL(b); music = new Audio(musicUrl); music.loop = true; if (!video.paused) music.play().catch(() => {}); }
      else if (musicId) note('The music for this preset is missing. Upload the MP3 again.');
    }
    if (music) music.volume = work.preset.musicVol / 100;
  }
  loop(); go();
  live.add(s);
  return Object.assign(s, { sound, play: go, pause: () => video.pause(), restart() { video.currentTime = 0; if (music) music.currentTime = 0; go(); },
    stop() { video.pause(); },
    close() { closed = true; live.delete(s); cancelAnimationFrame(raf); dropMusic(); video.pause(); video.removeAttribute('src'); video.load(); gl.free(); URL.revokeObjectURL(url); } });
}

async function startExport() {
  if (exporting || !file) return;
  if (stage) stage.pause();
  const name = (own() ? own().name : (find(work.base) || {}).name || 'fight').toLowerCase().replace(/[^\p{L}\p{N}]+/gu, '-').replace(/^-|-$/g, '') || 'fight';
  if (exportUrl) URL.revokeObjectURL(exportUrl); exportUrl = '';
  ui.done.hidden = true; ui.exportNote.dataset.keep = '1'; ui.exportNote.textContent = 'Getting ready…'; ui.bar.value = 0;
  let said = -1;
  exporting = exportVideo(file.blob, copy(work.preset), (part, now, length) => {
    ui.bar.value = part * 100; const s = Math.floor(now);
    if (s !== said) { said = s; ui.exportNote.textContent = `Recording ${clock(now)} of ${clock(length)}. Keep this tab in front.`; }
  });
  ui.cancel.hidden = ui.bar.hidden = false; drawState(); ui.cancel.focus({ preventScroll: true });
  try {
    const r = await exporting.promise;
    if (r) {
      exportUrl = URL.createObjectURL(r.blob); ui.done.href = exportUrl; ui.done.download = `${name}.${r.ext}`; ui.done.textContent = `Download ${r.ext.toUpperCase()} (${(r.blob.size / 1e6).toFixed(1)} MB)`; ui.done.hidden = false;
      ui.exportNote.textContent = `Done: 1080 × 1920 ${r.ext.toUpperCase()}.`;
    } else ui.exportNote.textContent = 'Export cancelled.';
  } catch (e) { ui.exportNote.textContent = e.message; }
  exporting = null; ui.cancel.hidden = ui.bar.hidden = true; drawState();
  (ui.done.hidden ? ui.export : ui.done).focus({ preventScroll: true });
}

// A small original drawing for the swatches, used until a real still is available.
function scene() {
  const c = document.createElement('canvas'); c.width = 120; c.height = 150;
  const x = c.getContext('2d'), g = x.createLinearGradient(0, 0, 0, 150); g.addColorStop(0, '#2f6fc4'); g.addColorStop(.6, '#f3b27a'); g.addColorStop(1, '#5a3a34');
  x.fillStyle = g; x.fillRect(0, 0, 120, 150); x.fillStyle = '#fff3d0'; x.beginPath(); x.arc(84, 48, 20, 0, 7); x.fill();
  x.fillStyle = '#ffffff88'; for (let i = 0; i < 14; i++) { x.beginPath(); x.moveTo(84, 48); x.lineTo(84 + Math.cos(i * .45) * 200, 48 + Math.sin(i * .45) * 200); x.lineTo(84 + Math.cos(i * .45 + .03) * 200, 48 + Math.sin(i * .45 + .03) * 200); x.fill(); }
  const shape = (f, ...p) => { x.fillStyle = f; x.beginPath(); p.forEach(q => x.lineTo(q[0], q[1])); x.fill(); };
  shape('#2a4a2e', [0, 128], [40, 118], [120, 130], [120, 150], [0, 150]); shape('#c8281a', [34, 70], [66, 66], [62, 104], [38, 106]); shape('#1d2340', [38, 104], [62, 104], [80, 136], [66, 138], [50, 114], [36, 140], [22, 138]);
  shape('#e3a57c', [62, 68], [98, 58], [100, 66], [64, 80]); shape('#e3a57c', [42, 50], [58, 48], [58, 66], [44, 68]); shape('#16141c', [36, 54], [30, 36], [42, 42], [46, 28], [54, 40], [64, 32], [60, 50]);
  return c.toDataURL('image/png');
}

function stop() {
  held = true;
  if (exporting) exporting.cancel();
  if (stage) { closeStage(); if (ui) { ui.start.hidden = false; paintStage('look'); } }
  // Boxes styled by apply(): silence the music and pause the clip. The host removes its own iframe.
  for (const s of [...live]) { if (s.pauseClip) s.pauseClip(); s.stop(); }
}

// Songs for the automatic edit. The start point is the most intense stretch: loud, and full of sudden hits.
async function addSong(f) {
  const ctx = new (window.OfflineAudioContext || window.webkitOfflineAudioContext)(1, 1, 22050);
  const a = await ctx.decodeAudioData(await f.arrayBuffer()), d = a.getChannelData(0), hop = Math.floor(a.sampleRate / 4), e = [];
  for (let i = 0; i + hop <= d.length; i += hop) { let n = 0; for (let j = i; j < i + hop; j += 4) n += d[j] * d[j]; e.push(Math.sqrt(n / (hop / 4))); }
  const span = Math.min(80, e.length), power = e.map((v, i) => v + 1.5 * Math.max(0, v - (e[i - 1] || 0)));
  let sum = 0, best = -1, at = 0;
  for (let i = 0; i < e.length; i++) { sum += power[i]; if (i >= span) sum -= power[i - span]; if (i >= span - 1 && sum > best + 1e-6) { best = sum; at = i - span + 1; } }
  const id = 'song-' + Date.now().toString(36) + Math.random().toString(36).slice(2, 6), kept = await blobs.set(id, f);
  return { id, name: f.name.replace(/\.[^.]+$/, '').slice(0, 80), start: at / 4, kept };
}
window.FightStudio = { brandCaption, addSong, getSong: id => /^song-[a-z0-9]+$/.test(id) ? blobs.get(id) : undefined, removeSong: id => blobs.del(id), exportFile: (f, p, on) => exportVideo(f, clean(p), on), mount, open, apply, stop, list: () => all().map(p => ({ id: p.id, name: p.name })) };
}());
