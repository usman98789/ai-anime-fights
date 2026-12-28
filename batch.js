// The hosted dashboard exports settings. Only the loopback worker can write to Drive.
window.DriveBatch = (() => {
  const byId = id => document.getElementById(id);
  let getKeys = () => [], running = false, timer;
  function refresh() {
    const n = getKeys().length;
    byId('batchCount').textContent = n + (n === 1 ? ' matching clip' : ' matching clips');
    byId('batchRun').disabled = running || !n;
    byId('batchExport').disabled = !n;
  }
  function settings() {
    const { texts, text } = AutoEdit.get();
    return { keys: getKeys(), texts, text };
  }
  function songs(items) {
    const menu = byId('batchSong'), selected = menu.value;
    menu.replaceChildren(...items.map(song => new Option(song.name, song.id)));
    if (items.some(song => song.id === selected)) menu.value = selected;
    if (!items.length) menu.add(new Option('Local default, if configured', ''));
    menu.disabled = !items.length;
  }
  async function uploadSong(key) {
    const blob = await FightStudio.getSong(key);
    if (!blob?.size) throw new Error('This song is missing. Remove it from Songs and add it again.');
    if (blob.size > 25 * 1024 * 1024) throw new Error('Choose a background song under 25 MiB.');
    byId('batchStatus').textContent = 'Preparing background music…';
    const response = await fetch('/api/batch-song', {
      method: 'POST', mode: 'same-origin', redirect: 'error',
      headers: { 'Content-Type': 'application/octet-stream' }, body: blob
    });
    if (!response.ok) throw new Error('Could not load the background song. Check the local worker and audio file.');
    const { id } = await response.json();
    if (!/^[a-f0-9]{64}$/.test(id)) throw new Error('The local worker did not confirm the song.');
    return id;
  }
  function save() {
    const json = JSON.stringify(settings(), null, 2);
    const link = document.createElement('a');
    link.download = 'drive-batch.json';
    link.href = URL.createObjectURL(new Blob([json], { type: 'application/json' }));
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 1000);
  }
  async function poll() {
    clearTimeout(timer);
    try {
      const response = await fetch('/api/batch', { cache: 'no-store' });
      if (!response.ok) throw new Error();
      const data = await response.json();
      if (typeof data.running !== 'boolean') throw new Error();
      running = data.running;
      const run = byId('batchRun');
      run.hidden = false;
      byId('batchSound').hidden = false;
      run.textContent = running ? 'Editing…' : data.local ? 'Render 3 locally' : 'Send 3 to Drive';
      if (data.local) byId('batchTitle').textContent = '3 local edits';
      byId('batchHint').textContent = 'Skips finished edits and unavailable clips. Keep the terminal open.';
      byId('batchStatus').textContent = data.message;
      byId('batchFiles').replaceChildren(...data.saved.map(name => {
        const item = document.createElement('li');
        item.textContent = name;
        return item;
      }));
      refresh();
      if (running) timer = setTimeout(poll, 1500);
    } catch {
      if (running) {
        byId('batchStatus').textContent = 'Lost connection to the local worker. Checking again…';
        timer = setTimeout(poll, 4000);
      }
    }
  }
  async function start() {
    if (running || location.hostname !== '127.0.0.1') return;
    running = true;
    refresh();
    try {
      const batch = settings(), key = byId('batchSong').value;
      if (key) batch.songId = await uploadSong(key);
      const r = await fetch('/api/batch', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(batch)
      });
      if (!r.ok && r.status !== 409) throw new Error('Could not start the batch. Check the worker and your filters.');
      await poll();
    } catch (error) {
      running = false;
      byId('batchStatus').textContent = error.message || 'Could not start the batch. Check the worker and your filters.';
      refresh();
    }
  }
  function init(keys) {
    getKeys = keys;
    byId('batchSaved').onchange = refresh;
    byId('batchAdd').onclick = () => byId('afs').click();
    byId('batchTexts').onclick = () => {
      byId('atx').focus();
      byId('atx').scrollIntoView({ block: 'center' });
    };
    byId('batchExport').onclick = save;
    byId('batchRun').onclick = start;
    if (location.hostname === '127.0.0.1') poll();
  }
  return { init, refresh, songs };
})();
