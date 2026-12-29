// Song editor P1 browser flow (card 4445bf3b). Same way of running as panel_flow.js, against a FRESH tests/e2e/fixture_server.py.
// Covers: Edit from Library, change text, Save as new revision (r1 untouched), Render, Play, like an element, reload and see it,
// unsaved text surviving a reload.
async (page) => {
  const BASE = 'http://10.89.0.105:8765/api/apps/dj/panel/';
  const out = [];
  const ok = (name, cond, extra) => { out.push((cond ? 'PASS ' : 'FAIL ') + name + (extra ? ' :: ' + extra : '')); if (!cond) throw new Error('FAIL ' + name + ' :: ' + extra + '\n' + out.join('\n')); };
  const sha = (rev) => page.evaluate(async (r) => (await (await fetch('../library/songs/ok-aurora/revisions/' + r, { cache: 'no-store' })).json()).revision.source_sha256, rev);
  try {
  await page.goto(BASE + '#library');
  await page.evaluate(() => localStorage.clear());
  await page.waitForSelector('#songs .track');
  await page.locator('#songs .track', { hasText: 'Aurora Static' }).click();
  const sha1 = await sha(1);
  await page.locator('#edit-btn').click();
  await page.waitForSelector('#view-edit:not([hidden]) textarea.src');
  ok('Edit opens the editor on #edit/ok-aurora/1', /#edit\/ok-aurora\/1$/.test(page.url()) && await page.locator('#view-library').isHidden());
  const orig = await page.locator('textarea.src').first().inputValue();
  ok('source is shown and editable', orig.length > 0);
  // Try it: hear the unsaved text, nothing is saved, the textarea keeps the text (card 4455bf3b-81de)
  const tried = orig + '\n# edited in the browser\n';
  await page.locator('textarea.src').first().fill(tried);
  const revsBefore = await page.evaluate(async () => (await (await fetch('../library/songs', { cache: 'no-store' })).json()).songs.find((x) => x.id === 'ok-aurora').revisions.length);
  await page.locator('#ed-try').click();
  await page.waitForFunction(() => /Ready|plays/.test(document.getElementById('ed-try-status').textContent), null, { timeout: 40000 });
  ok('Try it renders the unsaved text', true, await page.locator('#ed-try-status').innerText());
  await page.waitForFunction(() => /^0:0[1-3] \/ 1:0/.test(document.getElementById('ed-try-time').textContent), null, { timeout: 20000 });
  ok('Try it plays and the clock moves', true, await page.locator('#ed-try-time').innerText());
  ok('textarea still holds the unsaved text', (await page.locator('textarea.src').first().inputValue()) === tried);
  ok('hash unchanged and no revision was made', /#edit\/ok-aurora\/1$/.test(page.url()) &&
     (await page.evaluate(async () => (await (await fetch('../library/songs', { cache: 'no-store' })).json()).songs.find((x) => x.id === 'ok-aurora').revisions.length)) === revsBefore);
  await page.locator('#ed-f-note').fill('e2e edit');
  await page.locator('#ed-save').click();
  await page.waitForFunction(() => /#edit\/ok-aurora\/2$/.test(location.hash), null, { timeout: 15000 });
  ok('Save moves to the new revision r2', true, page.url());
  await page.waitForSelector('#ed-hist .revrow[data-rev="1"]');
  ok('history shows r2 from r1', /from r1/.test(await page.locator('#ed-hist .revrow[data-rev="2"]').innerText()));
  ok('r2 holds the edited text', /edited in the browser/.test(await page.locator('textarea.src').first().inputValue()));
  ok('r1 is byte-identical afterwards (same source hash)', (await sha(1)) === sha1);
  await page.getByRole('button', { name: 'Render preview' }).click();
  await page.waitForSelector('#ed-play', { timeout: 30000 });
  ok('Render finishes and Play appears', true, await page.locator('#ed-render-state').innerText());
  await page.locator('#ed-play').click();
  await page.waitForFunction(() => /^0:0[1-3] \/ 0:03/.test(document.getElementById('ed-time').textContent), null, { timeout: 15000 });
  ok('Play advances the clock', true, await page.locator('#ed-time').innerText());
  await page.locator('#ed-el-text').fill('bass');
  await page.locator('#ed-el-from').fill('1');
  await page.locator('#ed-el-to').fill('5');
  await page.getByRole('button', { name: 'Add element label' }).click();
  await page.waitForFunction(() => /bass \(1–5 s\)/.test(document.getElementById('ed-labels').textContent), null, { timeout: 10000 });
  ok('element label shows', true, await page.locator('#ed-labels').innerText());
  await page.locator('textarea.src').first().fill('# unsaved draft\n');
  await page.reload();
  await page.waitForSelector('#ed-labels .listitem');
  ok('label survives a reload', /bass \(1–5 s\)/.test(await page.locator('#ed-labels').innerText()));
  ok('unsaved text survives a reload', (await page.locator('textarea.src').first().inputValue()) === '# unsaved draft\n');
  const ds = await page.evaluate(async () => (await (await fetch('../library/feedback?format=json', { cache: 'no-store' })).json()).feedback);
  ok('dataset endpoint returns the label', ds.length === 1 && ds[0].element === 'bass' && ds[0].revision === 2, JSON.stringify(ds));
  await page.screenshot({ path: '/opt/aw-workspace/.tmp/playwright/song-editor.png' });
  return out.join('\n');
  } catch (e) { throw new Error(String(e.message).split('\n')[0] + '\n' + out.join('\n')); }
}
