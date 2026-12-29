// The hosted dashboard passes clip IDs only. Only the local worker can publish.
window.InstagramBatch = (() => {
  const account = 'kitemakesgames';
  const byId = id => document.getElementById(id);
  const loopback = location.hostname === '127.0.0.1';
  let getKeys = () => [], visibleKeys = () => [], running = false, worker = null, timer, checking = loopback;
  function status(message) {
    byId('quickStatus').textContent = byId('batchStatus').textContent = message;
  }
  function pendingBatch() {
    return worker?.local ? null : worker?.pending;
  }
  function actionLabel() {
    if (loopback && !worker) return checking || running ? 'Connecting…' : 'Reconnect';
    if (running) return worker.local ? 'Editing…' : 'Publishing…';
    if (pendingBatch()) return 'Resume batch';
    return worker?.local ? 'Render 3 locally' : 'Publish 3 Reels';
  }
  function refresh() {
    const batchKeys = getKeys(), n = batchKeys.length;
    const pending = pendingBatch();
    const needsSelection = !pending && (!loopback || worker);
    byId('batchCount').textContent = n + (n === 1 ? ' matching clip' : ' matching clips');
    byId('batchRun').disabled = checking || running || (needsSelection && !n);
    byId('batchExport').disabled = !n;
    const keys = visibleKeys();
    byId('quickPush').disabled = checking || running || (needsSelection && !keys.length);
    const count = Math.min(3, keys.length);
    byId('quickSummary').textContent = (count ? 'Next ' + count : 'No matches') + ' · makeanime.app · Music 60%';
    const mode = !loopback ? 'Hosted preview' : worker ? 'Local worker connected' : checking ? 'Connecting…' : 'Disconnected';
    byId('quickAccount').textContent = byId('batchAccount').textContent = worker?.local
      ? 'Local render only · No publishing' : mode + ' · Instagram @' + account;
    byId('quickLabel').textContent = byId('batchRun').textContent = actionLabel();
    byId('batchSound').hidden = !worker || !!pending;
    byId('batchHint').textContent = !loopback ? 'Open the local dashboard to confirm publishing. Save settings to keep custom captions.' :
      !worker ? 'Start the local dashboard and reconnect.' : worker.local ? 'Keep the terminal open while editing.' :
      'Post Bridge publishes up to three new Reels after you confirm. Keep the terminal open.';
    if (pending) {
      byId('quickMusic').hidden = true;
      byId('quickSummary').textContent = byId('batchHint').textContent =
        `Previous batch · ${pending.count} remaining · Check ${pending.next} first`;
    }
    if (!loopback) {
      for (const [prefix, selection] of [['quick', keys], ['batch', batchKeys]]) {
        if (selection.length) byId(prefix + 'Open').href = 'http://127.0.0.1:8715/#instagram=' + selection.join(',');
        else byId(prefix + 'Setup').hidden = true;
      }
    }
  }
  function settings() {
    const { texts, text } = AutoEdit.get();
    return { keys: getKeys(), texts, text };
  }
  function songs(items) {
    const menu = byId('batchSong');
    let selected = menu.value;
    try { selected ||= localStorage.getItem('aaf-batch-song') || localStorage.getItem('aaf-drive-song'); } catch {}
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
    if (!response.ok) throw await serverError(response, 'Could not load the background song. Check the local worker and audio file.');
    const { id } = await response.json();
    if (!/^[a-f0-9]{64}$/.test(id)) throw new Error('The local worker did not confirm the song.');
    return id;
  }
  function save() {
    const json = JSON.stringify(settings(), null, 2);
    const link = document.createElement('a');
    link.download = 'instagram-batch.json';
    link.href = URL.createObjectURL(new Blob([json], { type: 'application/json' }));
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 1000);
  }
  function results(data) {
    const rows = data.results?.length ? data.results : data.saved.map(name => ({ name }));
    const items = rows.map(({ name, url }) => {
      const item = document.createElement('li');
      item.textContent = name;
      if (!data.local && /^https:\/\/(?:www\.)?instagram\.com\//i.test(url)) {
        const link = document.createElement('a');
        link.href = url;
        link.target = '_blank';
        link.rel = 'noopener noreferrer';
        link.textContent = 'View on Instagram';
        item.append(' · ', link);
      }
      return item;
    });
    byId('quickFiles').replaceChildren(...items.map(item => item.cloneNode(true)));
    byId('batchFiles').replaceChildren(...items);
  }
  async function serverError(response, fallback) {
    const data = await response.json().catch(() => null);
    return new Error(typeof data?.error === 'string' ? data.error : fallback);
  }
  async function poll() {
    clearTimeout(timer);
    checking = true;
    try {
      const response = await fetch('/api/batch', { cache: 'no-store', mode: 'same-origin', redirect: 'error' });
      if (!response.ok) throw await serverError(response, 'Could not reach the local worker.');
      const data = await response.json();
      if (typeof data.running !== 'boolean' || typeof data.local !== 'boolean' || !Array.isArray(data.saved) ||
          (!data.local && data.account !== account)) {
        throw new Error('Publishing blocked. Check the local worker and Instagram account @' + account + '.');
      }
      const pending = data.pending;
      if (!data.local && pending != null && (!/^[a-f0-9]{64}$/.test(pending.id) ||
          typeof pending.next !== 'string' || !/^[\w-]+$/.test(pending.next) ||
          !Number.isInteger(pending.count) || pending.count < 1 || pending.count > 3)) {
        throw new Error('Could not verify the interrupted batch. Check the local worker.');
      }
      worker = data;
      running = data.running;
      status(data.message);
      results(data);
      if (running) timer = setTimeout(poll, 1500);
    } catch (error) {
      worker = null;
      if (running) {
        status('Lost connection to the local worker. Checking batch status again…');
        timer = setTimeout(poll, 4000);
      } else status(error.message || 'Could not reach the local worker.');
    } finally {
      checking = false;
      refresh();
    }
  }
  async function start(quick = false) {
    if (running || checking) return;
    if (!loopback) {
      const panel = byId(quick ? 'quickSetup' : 'batchSetup');
      panel.hidden = !panel.hidden;
      return;
    }
    if (!worker) return poll();
    const pending = pendingBatch();
    let batch, key;
    if (pending) {
      const reels = pending.count === 1 ? '1 remaining Reel' : pending.count + ' remaining Reels';
      if (!window.confirm(`Check and resume the previous selection starting with ${pending.next}?\n\nPost Bridge will ignore the current selection and publish up to ${reels} publicly on Instagram @${account} with the caption “makeanime.app”.`)) return;
      batch = { publishTo: account, resumeId: pending.id };
    } else {
      batch = quick ? { preset: 'makeanime', keys: visibleKeys() } : settings();
      if (!batch.keys.length) return;
      key = quick && worker.defaultSong ? '' : byId('batchSong').value;
      if ((quick || !worker.local) && !worker.defaultSong && !key) {
        byId('quickMusic').hidden = false;
        status('Choose a background song before starting the batch.');
        byId(quick ? 'quickAdd' : 'batchAdd').focus();
        return;
      }
      byId('quickMusic').hidden = true;
      if (!worker.local) {
        if (!window.confirm(`Publish up to 3 new clips publicly as Instagram Reels on @${account} now via Post Bridge?\n\nEach Instagram caption will say “makeanime.app”.`)) return;
        batch.publishTo = account;
      }
    }
    running = true;
    status(pending ? 'Checking the previous batch…' : 'Checking for new clips…');
    byId('quickFiles').replaceChildren();
    byId('batchFiles').replaceChildren();
    refresh();
    try {
      if (key) batch.songId = await uploadSong(key);
      const r = await fetch('/api/batch', {
        method: 'POST', mode: 'same-origin', redirect: 'error', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(batch)
      }).catch(() => {
        worker = null;
        throw new Error('Could not confirm whether the batch started. Reconnect to check its status before trying again.');
      });
      if (!r.ok && r.status !== 409) {
        if (r.status === 403) worker = null;
        throw await serverError(r, r.status === 422 ? 'Choose your background song and try again.' :
          'Could not start the batch. Check the local worker and your filters.');
      }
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
      try { localStorage.setItem('aaf-batch-song', e.target.value); } catch {}
    };
    byId('quickAdd').onclick = () => byId('afs').click();
    byId('quickPush').onclick = () => start(true);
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
