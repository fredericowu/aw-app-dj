// Operator panel browser flow. Run against tests/e2e/fixture_server.py with Playwright (the Kali browser MCP's
// browser_run_code_unsafe takes this function as is; plain Playwright: `await flow(page, BASE)`).
// Covers: Radio panel like/dislike of the heard track (card 4455bf3b), Library list, render status chips + failure reason, Play sample, Retry render, Render all missing/failed.
async (page) => {
  const BASE = 'http://10.89.0.115:8765/api/apps/dj/panel/';
  const out = [];
  const ok = (name, cond, extra) => { out.push((cond ? 'PASS ' : 'FAIL ') + name + (extra ? ' :: ' + extra : '')); if (!cond) throw new Error('FAIL ' + name + ' :: ' + extra + '\n' + out.join('\n')); };
  const counts = async () => (await page.locator('#rb-counts').innerText()).trim();
  const waitCounts = async (re, ms = 90000) => { await page.waitForFunction((s) => new RegExp(s).test(document.getElementById('rb-counts').textContent), re.source, { timeout: ms }); return counts(); };
  const row = (title) => page.locator('#songs .track', { hasText: title });

  // Radio panel stubs: the fixture has no station, so serve a fake on-air entry and a fake native HLS player (#audio only).
  const entry = (sid, t0, t1) => ({ id: 1, song_id: sid, revision: 1, title: sid, engine: 'strudel', start: t0, end: t1, source: 'rotation' });
  let heard = [entry('ok-aurora', 0, 1e10)];
  await page.route('**/api/apps/dj/station', r => r.fulfill({ json: { state: 'on_air', current: heard[0], next: null, queue: [] } }));
  await page.route('**/now-playing', r => r.fulfill({ json: { clock: 'program-date-time', standby: false, entries: heard } }));
  await page.route('**/live.m3u8', r => r.abort());
  await page.addInitScript(() => {
    const P = HTMLMediaElement.prototype, mine = (e) => e.id === 'audio';
    const cpt = P.canPlayType; P.canPlayType = function (t) { return mine(this) ? 'probably' : cpt.call(this, t); };
    P.getStartDate = function () { return new Date(0); };
    const pd = Object.getOwnPropertyDescriptor(P, 'paused'), ct = Object.getOwnPropertyDescriptor(P, 'currentTime');
    Object.defineProperty(P, 'paused', { get() { return mine(this) ? false : pd.get.call(this); } });
    Object.defineProperty(P, 'currentTime', { get() { return mine(this) ? Date.now() / 1000 : ct.get.call(this); }, set(v) { if (!mine(this)) ct.set.call(this, v); } });
    const pl = P.play; P.play = function () { return mine(this) ? Promise.resolve() : pl.call(this); };
    Object.defineProperty(window, 'Hls', { get() { return undefined; }, set() {} });
  });
  const activeLabels = async () => { const rows = await page.evaluate(async () => (await (await fetch('../library/songs/ok-aurora/revisions/1')).json()).feedback); const gone = new Set(rows.filter(l => l.action === 'retract').map(l => l.ref)); return rows.filter(l => l.action === 'label' && !gone.has(l.id)); };

  try {
  await page.goto(BASE + '#library');
  await page.waitForSelector('#songs .track');
  // 8 Radio panel: like / dislike the track being heard
  await page.goto(BASE + '#onair');
  await page.waitForSelector('#fb-like');
  ok('rating is disabled until Listen is pressed', await page.locator('#fb-like').isDisabled() && /Press Listen/.test(await page.locator('#fb-msg').innerText()));
  await page.locator('#play').click();
  await page.waitForFunction(() => !document.getElementById('fb-like').disabled, null, { timeout: 15000 });
  ok('like/dislike enabled and name the heard track', /ok-aurora/.test(await page.locator('#fb-like').getAttribute('aria-label')), await page.locator('#fb-msg').innerText());
  for (let i = 0; i < 5; i++) await page.locator('#fb-like').click({ force: true });
  await page.waitForTimeout(1500);
  let labs = await activeLabels();
  ok('five like clicks leave at most one active like (toggle), never five', labs.length <= 1 && labs.every(l => l.verdict === 'like' && l.scope === 'revision'), JSON.stringify(labs.map(l => l.verdict)));
  if (labs.length === 0) { await page.locator('#fb-like').click(); await page.waitForFunction(() => document.getElementById('fb-like').getAttribute('aria-pressed') === 'true'); }
  ok('pressed state shows my like and the label is whole-revision', (await page.locator('#fb-like').getAttribute('aria-pressed')) === 'true' && (await activeLabels()).length === 1);
  await page.locator('#fb-dislike').click();
  await page.waitForFunction(() => document.getElementById('fb-dislike').getAttribute('aria-pressed') === 'true' && document.getElementById('fb-like').getAttribute('aria-pressed') === 'false', null, { timeout: 10000 });
  labs = await activeLabels();
  ok('dislike replaces the like (one active label)', labs.length === 1 && labs[0].verdict === 'dislike', JSON.stringify(labs.map(l => l.verdict)));
  await page.locator('#fb-dislike').click();
  await page.waitForFunction(() => document.getElementById('fb-dislike').getAttribute('aria-pressed') === 'false', null, { timeout: 10000 });
  ok('clicking the same verdict again retracts it', (await activeLabels()).length === 0);
  // crossfade: two entries live at once, the control is disabled
  heard = [entry('ok-aurora', 0, 1e10), entry('ok-harbour', 0, 1e10)];
  await page.waitForFunction(() => document.getElementById('fb-like').disabled, null, { timeout: 15000 });
  ok('crossfade disables the control', /Crossfading/.test(await page.locator('#fb-msg').innerText()), await page.locator('#fb-msg').innerText());
  await page.goto(BASE + '#library');
  await page.waitForSelector('#songs .track');
  // 1 Library list
  ok('library lists 8 songs', (await page.locator('#songs .track').count()) === 8, String(await page.locator('#songs .track').count()));
  ok('library counts start 3/5/0', /^3 rendered · 5 not rendered · 0 failed/.test(await counts()), await counts());
  // 2 render chips
  ok('rendered song chip says Rendered', /Rendered/.test(await row('Aurora Static').innerText()));
  ok('unrendered song chip says Not rendered', /Not rendered/.test(await row('Missing One').innerText()));
  // 3 Play sample
  await row('Aurora Static').click();
  await page.getByRole('button', { name: 'Preview', exact: true }).click();
  await page.locator('#pv-btn').click();
  const pvr = await page.evaluate(async () => { const r = await fetch('../library/songs/ok-aurora/revisions/1/preview', { cache: 'no-store' }); return { s: r.status, t: r.headers.get('content-type'), n: (await r.arrayBuffer()).byteLength }; });
  ok('preview route serves audio/mp4', pvr.s === 200 && /audio\/mp4/.test(pvr.t) && pvr.n > 1000, JSON.stringify(pvr));
  await page.waitForFunction(() => /^0:0[1-3] \/ 0:03/.test(document.getElementById('pv-time').textContent), null, { timeout: 15000 });
  ok('Play sample advances the clock', true, await page.locator('#pv-time').innerText());
  await page.waitForFunction(() => /Play sample/.test(document.getElementById('pv-btn').textContent) && /^0:03/.test(document.getElementById('pv-time').textContent), null, { timeout: 15000 });
  ok('Play sample ends and the button returns to Play', true, await page.locator('#pv-time').innerText());
  // 4 Render all missing/failed
  await page.locator('#render-all').click();
  await page.waitForFunction(() => /Queued 5 renders/.test(document.getElementById('rb-msg').textContent), null, { timeout: 15000 });
  ok('Render all queues the 5 missing', true, await page.locator('#rb-msg').innerText());
  const done = await waitCounts(/^6 rendered · 0 not rendered · 2 failed/);
  ok('library finishes 6 rendered / 0 not rendered / 2 failed', true, done);
  // 5 failure reasons visible
  const chip = (await row('Broken Horizon').innerText()).replace(/\s+/g, ' ');
  ok('failed chip names the reason', /Render failed \(TypeError: cannot unpack/.test(chip), chip);
  ok('row tooltip carries the full reason', /TypeError: cannot unpack/.test(await row('Broken Horizon').getAttribute('title')));
  await row('Broken Horizon').click();
  await page.waitForSelector('#render-state');
  ok('detail pane shows the reason and Retry render', /Render failed: python exited 1/.test(await page.locator('#render-state').innerText()) && await page.getByRole('button', { name: 'Retry render' }).isVisible());
  ok('flaky chip shows the limit', /Render failed \(memory limit 1024 MB\)/.test((await row('Flaky Weather').innerText()).replace(/\s+/g, ' ')), (await row('Flaky Weather').innerText()).replace(/\s+/g, ' '));
  // 6 Retry render on one song
  await row('Flaky Weather').click();
  await page.getByRole('button', { name: 'Retry render' }).click();
  await page.waitForFunction(() => /Rendered/.test([...document.querySelectorAll('#songs .track')].find(t => /Flaky Weather/.test(t.textContent)).textContent), null, { timeout: 60000 });
  const after = await waitCounts(/^7 rendered · 0 not rendered · 1 failed/, 30000);
  ok('Retry render fixes the flaky song', true, after);
  // 7 Render all again retries only what still fails
  await page.locator('#render-all').click();
  await page.waitForFunction(() => /Queued 1 render\./.test(document.getElementById('rb-msg').textContent), null, { timeout: 15000 });
  ok('Render all retries only the still-failing song', true, await page.locator('#rb-msg').innerText());
  await page.waitForTimeout(3000);
  ok('broken stays failed, counts unchanged', /^7 rendered · 0 not rendered · 1 failed/.test(await counts()), await counts());
  await page.screenshot({ path: '/opt/aw-workspace/.tmp/playwright/panel-render-all.png' });
  return out.join('\n');
  } catch (e) { throw new Error(String(e.message).split('\n')[0] + '\n' + out.join('\n')); }
}
