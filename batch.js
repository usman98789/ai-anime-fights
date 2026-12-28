// The hosted dashboard passes clip IDs only. Drive and music stay with the local renderer.
window.DriveBatch = (() => {
  const byId = id => document.getElementById(id);
  const loopback = location.hostname === '127.0.0.1';
  let getKeys = () => [], visibleKeys = () => [], running = false, worker = null, timer;
  function status(message) {
    byId('quickStatus').textContent = byId('batchStatus').textContent = message;
  }
  function refresh() {
    const n = getKeys().length;
    byId('batchCount').textContent = n + (n === 1 ? ' matching clip' : ' matching clips');
    byId('batchRun').disabled = running || !n;
    byId('batchExport').disabled = !n;
    const keys = visibleKeys();
    byId('quickPush').disabled = running || !keys.length;
    const count = Math.min(3, keys.length);
    byId('quickSummary').textContent = (count ? 'Next ' + count : 'No matches') + ' · makeanime.app · Music 40%';
    byId('quickLabel').textContent = running ? 'Editing…' : worker?.local ? 'Render 3 locally' : 'Push to G Drive';
    if (!worker && keys.length) {
      byId('quickOpen').href = 'http://127.0.0.1:8715/#drive=' + keys.join(',');
    } else {
      byId('quickSetup').hidden = true;
      byId('quickOpen').removeAttribute('href');
    }
  }
  function settings() {
    const { texts, text } = AutoEdit.get();
    return { keys: getKeys(), texts, text };
  }
  function songs(items) {
    const menu = byId('batchSong');
    let selected = menu.value;
    try { selected ||= localStorage.getItem('aaf-drive-song'); } catch {}
    menu.replaceChildren(...items.map(song => new Option(song.name, song.id)));
    if (items.some(song => song.id === selected)) menu.value = selected;
    if (!items.length) menu.add(new Option('Local default, if configured', ''));
    menu.disabled = !items.length;
  }
  async function uploadSong(key) {
    const blob = await FightStudio.getSong(key);
    if (!blob?.size) throw new Error('This song is missing. Remove it from Songs and add it again.');
    if (blob.size > 25 * 1024 * 1024) throw new Error('Choose a background song under 25 MiB.');
    status('Preparing background music…');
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
      worker = data;
      running = data.running;
      const run = byId('batchRun');
      run.hidden = false;
      byId('batchSound').hidden = false;
      run.textContent = running ? 'Editing…' : data.local ? 'Render 3 locally' : 'Send 3 to Drive';
      if (data.local) byId('batchTitle').textContent = '3 local edits';
      byId('batchHint').textContent = 'Skips finished edits and unavailable clips. Keep the terminal open.';
      status(data.message);
      byId('batchFiles').replaceChildren(...data.saved.map(name => {
        const item = document.createElement('li');
        item.textContent = name;
        return item;
      }));
      refresh();
      if (running) timer = setTimeout(poll, 1500);
    } catch {
      if (running) {
        status('Lost connection to the local worker. Checking again…');
        timer = setTimeout(poll, 4000);
      }
    }
  }
  async function start(quick = false) {
    if (running || !worker) return;
    const batch = quick ? { preset: 'makeanime', keys: visibleKeys() } : settings();
    if (!batch.keys.length) return;
    const key = quick && worker.defaultSong ? '' : byId('batchSong').value;
    if (quick && !worker.defaultSong && !key) {
      byId('quickMusic').hidden = false;
      byId('quickAdd').focus();
      return;
    }
    byId('quickMusic').hidden = true;
    running = true;
    status('Checking for new clips…');
    refresh();
    try {
      if (key) batch.songId = await uploadSong(key);
      const r = await fetch('/api/batch', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(batch)
      });
      if (r.status === 422) throw new Error('Choose your background song and try again.');
      if (!r.ok && r.status !== 409) throw new Error('Could not start the batch. Check the worker and your filters.');
      await poll();
    } catch (error) {
      running = false;
      status(error.message || 'Could not start the batch. Check the worker and your filters.');
      refresh();
    }
  }
  function musicAdded(count) {
    if (byId('quickMusic').hidden) return;
    if (count) {
      byId('quickMusic').hidden = true;
      status('Song ready. Press the button again to start the batch.');
    } else {
      status('Could not read that song. Choose an MP3 under 25 MiB.');
    }
  }
  function init(keys, dashboardKeys) {
    getKeys = keys;
    visibleKeys = dashboardKeys;
    songs(AutoEdit.get().songs);
    byId('batchSong').onchange = e => {
      try { localStorage.setItem('aaf-drive-song', e.target.value); } catch {}
    };
    byId('quickAdd').onclick = () => byId('afs').click();
    byId('quickPush').onclick = async () => {
      if (loopback && !worker) await poll();
      if (worker) return start(true);
      byId('quickSetup').hidden = !byId('quickSetup').hidden;
    };
    byId('batchSaved').onchange = refresh;
    byId('batchAdd').onclick = () => byId('afs').click();
    byId('batchTexts').onclick = () => {
      byId('atx').focus();
      byId('atx').scrollIntoView({ block: 'center' });
    };
    byId('batchExport').onclick = save;
    byId('batchRun').onclick = () => start();
    refresh();
    if (loopback) poll();
  }
  return { init, refresh, songs, musicAdded };
})();
