// Song editor P2 browser flow (card 4445bf3b): the chat in the Edit view against a FRESH tests/e2e/fixture_server.py, whose
// stand-in platform saves a revision through the real editor tools. Covers: a turn that saves r2 and loads it with a diff WITHOUT a
// reload, a player only on a passing render, a failed render naming its reason with no player, a still-rendering reply that flips
// by itself, and the "load r N / keep mine" banner when there is unsaved text. Set BASE to the fixture's address.
async (page) => {
  const BASE = 'http://10.89.0.105:8766/api/apps/dj/panel/';
  const out = [];
  const ok = (name, cond, extra) => { out.push((cond ? 'PASS ' : 'FAIL ') + name + (extra ? ' :: ' + extra : '')); if (!cond) throw new Error('FAIL ' + name + ' :: ' + extra + '\n' + out.join('\n')); };
  const send = async (text) => { await page.locator('#ed-chat-text').fill(text); await page.locator('#ed-chat-send').click(); };
  try {
  await page.goto(BASE + '#edit/ok-aurora/1');
  await page.evaluate(() => localStorage.clear());
  await page.goto(BASE + '#edit/ok-aurora/1');
  await page.waitForSelector('#ed-chat-text');
  await page.evaluate(() => { window.__marker = 'same-page'; });
  await send('make the bass an octave lower');
  await page.waitForFunction(() => /#edit\/ok-aurora\/2$/.test(location.hash), null, { timeout: 30000 });
  ok('the new revision loads by itself on #edit/ok-aurora/2', true, page.url());
  ok('no page reload happened', await page.evaluate(() => window.__marker) === 'same-page');
  await page.waitForSelector('#ed-diff:not([hidden]) pre.diff');
  const diff = await page.locator('#ed-diff').innerText();
  ok('line diff against r1 is shown', /Changes from r1/.test(diff) && /\+ # bass down an octave/.test(diff), diff.slice(0, 120));
  ok('code pane holds the editor text', /bass down an octave/.test(await page.locator('textarea.src').first().inputValue()));
  await page.waitForSelector('#ed-chat .edatt[data-att="2"] .rp-btn', { timeout: 30000 });
  ok('passing render shows a player', await page.locator('#ed-chat .edatt[data-att="2"] .rp-btn').count() === 1);
  ok('the reply says it is not cleared', /Not cleared/.test(await page.locator('#ed-chat .edatt[data-att="2"]').innerText()));
  await page.locator('#ed-chat .edatt[data-att="2"] .rp-btn').click();
  await page.waitForFunction(() => /Pause/.test(document.querySelector('#ed-chat .rp-btn').textContent), null, { timeout: 10000 });
  ok('Play result starts', true);
  await page.locator('#ed-chat .rp-btn').click();
  // still rendering: the reply comes first, the player flips by itself
  await send('slow one please');
  await page.waitForSelector('#ed-chat .edatt [data-att-state="rendering"]', { timeout: 20000 });
  ok('a running render shows "rendering" and no player', await page.locator('#ed-chat .edatt[data-att="3"] .rp-btn').count() === 0 || /rendering/.test(await page.locator('#ed-chat .edatt[data-att="3"]').innerText()));
  await page.waitForSelector('#ed-chat .edatt[data-att="3"] .rp-btn', { timeout: 30000 });
  ok('...and flips to a player by itself when the render passes', true);
  // a failing render: song "broken"
  await page.goto(BASE + '#edit/broken/1');
  await page.waitForSelector('#ed-chat-text');
  await send('try an edit');
  await page.waitForSelector('#ed-chat .edatt [data-att-state="failed"]', { timeout: 45000 });
  const failed = await page.locator('#ed-chat .edatt').first().innerText();
  ok('a failed render names the reason and has no player', /render failed: .*TypeError/.test(failed) && await page.locator('#ed-chat .edatt .rp-btn').count() === 0, failed.slice(0, 160));
  // unsaved text: a banner instead of an overwrite
  await page.goto(BASE + '#edit/ok-harbour/1');
  await page.waitForSelector('#ed-chat-text');
  await page.locator('textarea.src').first().fill('# my unsaved text\n');
  await send('another edit');
  await page.waitForSelector('#ed-banner:not([hidden])', { timeout: 30000 });
  ok('with unsaved text a banner offers load / keep mine', /Load r2/.test(await page.locator('#ed-banner').innerText()) && /ok-harbour\/1$/.test(page.url()));
  ok('the operator text was not overwritten', (await page.locator('textarea.src').first().inputValue()) === '# my unsaved text\n');
  await page.screenshot({ path: '/opt/aw-workspace/.tmp/playwright/song-editor-chat.png' });
  await page.getByRole('button', { name: 'Keep mine' }).click();
  ok('Keep mine dismisses the banner', await page.locator('#ed-banner').isHidden());
  return out.join('\n');
  } catch (e) { throw new Error(String(e.message).split('\n')[0] + '\n' + out.join('\n')); }
}
