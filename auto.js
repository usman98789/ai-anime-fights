// Automatic edit: blurred zoomed copy behind, the whole clip fitted on top, a tint picked from its colours,
// one of the saved texts and one of the uploaded songs. Works on dashboard clips live, and on your own files as exports.
window.AutoEdit = (() => {
const oldDefaults = ['Wait for it', 'Who wins this?', 'Final round'];
function get() {
  let v = {};
  try { v = JSON.parse(localStorage.getItem('aaf-autoedit')) || {}; } catch (e) { /* defaults */ }
  const text = v.text || 'rotate';
  let texts = Array.isArray(v.texts) ? v.texts.map(String) : ['makeanime.app'];
  if (text === 'rotate' && texts.length === oldDefaults.length && texts.every((line, i) => line === oldDefaults[i])) {
    texts = ['makeanime.app'];
  }
  return { texts, text, songs: Array.isArray(v.songs) ? v.songs : [], flip: v.flip !== false };
}
const set = v => { try { localStorage.setItem('aaf-autoedit', JSON.stringify({ ...get(), ...v })); } catch (e) { /* this visit only */ } };

// Colour of a picture -> a look that suits it. n varies the choice between clips that measure the same.
function pickLook(image, n) {
  const c = document.createElement('canvas'); c.width = 24; c.height = 30;
  const g = c.getContext('2d', { willReadFrequently: true }); g.drawImage(image, 0, 0, 24, 30);
  const d = g.getImageData(0, 0, 24, 30).data; let light = 0, sat = 0, red = 0, warm = 0, cool = 0, green = 0, all = 0;
  for (let i = 0; i < d.length; i += 4) {
    const r = d[i], gr = d[i + 1], b = d[i + 2], hi = Math.max(r, gr, b), lo = Math.min(r, gr, b), k = hi - lo;
    light += (r * .3 + gr * .59 + b * .11) / 255; sat += hi ? k / hi : 0; all += k;
    if (hi === r) { if (gr - lo < k * .35) red += k; else warm += k; } else if (hi === gr) green += k; else cool += k;
  }
  const px = d.length / 4; light /= px; sat /= px; all = all || 1;
  const list = sat < .16 ? ['noir', 'bleach'] : red / all > .42 ? (light < .36 ? ['blood', 'teal'] : ['teal', 'gold']) : green / all > .4 ? ['toxic', 'teal'] : cool / all > .45 ? (light < .4 ? ['neon', 'cold'] : ['cold', 'teal']) : light > .55 ? ['film', 'gold'] : ['teal', 'gold'];
  return list[n % list.length];
}
const load = url => new Promise(ok => { const i = new Image(); i.onload = () => ok(i); i.onerror = () => ok(null); i.src = url; });
function preset(image, n, quiet) {
  const v = get(), lines = v.texts.filter(t => t.trim()), line = v.text === 'none' || !lines.length ? '' : v.text === 'rotate' ? lines[n % lines.length] : lines.includes(v.text) ? v.text : lines[0];
  const song = !quiet && v.songs.length ? v.songs[n % v.songs.length] : null;
  const caption = line.trim().toLowerCase() === 'makeanime.app' ? FightStudio.brandCaption()
    : { text: line, x: .5, y: .17, size: 9, style: 'anime', color: '#ffd60a' };
  return { name: 'Auto edit', look: image ? pickLook(image, n) : 'teal', strength: 72, flip: v.flip, fit: 'fit', song,
    texts: line ? [caption] : [],
    musicId: song && song.id, musicStart: song ? song.start : 0, musicVol: 40, clipVol: quiet ? 0 : 100 };
}
// Put a moving, zoomed, blurred copy behind a landscape clip. TikTok's own player already does this in a tall frame.
function stage(box, clip, front) {
  box.classList.add('auto'); box.classList.toggle('land', clip.p === 'yt' && !!clip.w);
  box.querySelectorAll('[data-back]').forEach(b => b.remove());
  if (clip.p === 'tt' || clip.p === 'yt' && !clip.w) return;
  const b = document.createElement(clip.p === 'yt' ? 'iframe' : 'img'); b.dataset.back = ''; b.setAttribute('aria-hidden', 'true'); b.tabIndex = -1;
  if (clip.p === 'yt') { b.allow = 'autoplay; encrypted-media'; b.referrerPolicy = 'strict-origin-when-cross-origin'; b.src = `https://www.youtube.com/embed/${encodeURIComponent(clip.id)}?autoplay=1&mute=1&controls=0&playsinline=1&loop=1&playlist=${encodeURIComponent(clip.id)}`; }
  else { b.alt = ''; b.src = thumb(clip); }
  box.insertBefore(b, front);
}
const unstage = box => { box.classList.remove('auto', 'land'); box.querySelectorAll('[data-back]').forEach(b => b.remove()); };
const thumb = c => `t/${encodeURIComponent(c.p + c.id)}.webp`;
async function dress(box, clip, n, quiet) {
  const front = box.querySelector('iframe:not([data-back])'); if (!front) return null;
  stage(box, clip, front);
  const p = preset(await load(thumb(clip)), n, quiet);
  if (clip.p === 'ig') p.texts.forEach(t => { if (t.style === 'anime') t.y = .945; });
  if (!front.isConnected || !box.classList.contains('auto')) return null;
  FightStudio.apply(box, p, clip); return p;
}
// First clear frame of a file, for its tint.
function still(file) {
  return new Promise(ok => { const v = document.createElement('video'), u = URL.createObjectURL(file), end = x => { ok(x); setTimeout(() => URL.revokeObjectURL(u), 500); };
    v.muted = true; v.playsInline = true; v.preload = 'auto'; v.onloadeddata = () => { v.currentTime = Math.min(2, (v.duration || 2) / 3); };
    v.onseeked = () => { const c = document.createElement('canvas'); c.width = 48; c.height = 60; c.getContext('2d').drawImage(v, 0, 0, 48, 60); end(c); }; v.onerror = () => end(null); setTimeout(() => end(null), 8000); v.src = u; });
}
return { get, set, dress, unstage, preset, still };
})();
