// Song editor visualizer + band audition browser flow (card 4455bf3b, slices S1+S2). Same way of running as editor_flow.js, against a
// FRESH tests/e2e/fixture_server.py (its "ok-tones" song has one tone at the centre of each of the six bands: 30, 122, 354, 1000, 3464, 10000 Hz).
// Needs a browser that lets a click start audio (Playwright clicks are gestures) and a running AudioContext.
async (page) => {
  const BASE = 'http://10.89.0.84:8771/api/apps/dj/panel/';
  const NAMES = ['sub', 'bass', 'low-mid', 'mid', 'presence', 'air'];
  const out = [];
  const ok = (name, cond, extra) => { out.push((cond ? 'PASS ' : 'FAIL ') + name + (extra ? ' :: ' + extra : '')); if (!cond) throw new Error('FAIL ' + name + ' :: ' + extra + '\n' + out.join('\n')); };
  const levels = () => page.evaluate((n) => Object.fromEntries(n.map((b) => [b, parseFloat(document.querySelector('.vis-band[data-band="' + b + '"]').dataset.db)])), NAMES);
  const nav = async (hash) => { await page.evaluate((x) => { location.hash = x; }, hash); };
  const settle = (ms) => page.waitForTimeout(ms || 1500);
  const songs = () => page.evaluate(async () => JSON.stringify((await (await fetch('../library/songs', { cache: 'no-store' })).json()).songs.map((s) => [s.id, s.revisions.length])));
  try {
  await page.goto(BASE + '#library');
  await page.reload();                      // a fresh document: no stale app.js from an earlier run
  await page.evaluate(() => localStorage.clear());
  await page.waitForSelector('#songs .track');
  const songsBefore = await songs();

  // (b) no render: a hint, no error, no spectrum
  await nav('edit/missing-one/1');
  await page.waitForSelector('#ed-vis-hint');
  ok('a revision with no render says "Render to see it"', (await page.locator('#ed-vis-hint').innerText()).trim() === 'Render to see it' && await page.locator('#ed-vis-hint').isVisible() && await page.locator('#ed-vis-body').isHidden());
  ok('no error is shown for it', (await page.locator('#ed-visual .bad, #ed-visual .msg.bad').count()) === 0);

  // (a) a rendered revision animates the bars
  await nav('edit/ok-tones/1');
  await page.waitForSelector('#ed-play');
  await page.waitForFunction(() => document.getElementById('ed-vis-body') && !document.getElementById('ed-vis-body').hidden);
  ok('the hint is gone and the section is built', await page.locator('#ed-vis-hint').isHidden());
  await page.waitForFunction(() => { const c = document.getElementById('ed-vis-wave'); return c && c.getContext('2d').getImageData(0, 0, c.width, c.height).data.some((v) => v); }, null, { timeout: 10000 });
  ok('the waveform is drawn from the waveform route', true);
  await page.evaluate(() => { document.getElementById('ed-vis-body').__mark = 1; });
  await page.locator('#ed-play').click();
  await page.waitForFunction(() => /^0:0[1-9] \//.test(document.getElementById('ed-time').textContent), null, { timeout: 20000 });
  await settle();
  const base = await levels();
  ok('every band shows its tone while playing', NAMES.every((n) => base[n] > -60), JSON.stringify(base));

  const mute = (b) => page.locator('button[data-vis="mute"][data-band="' + b + '"]').click();
  const solo = (b) => page.locator('button[data-vis="solo"][data-band="' + b + '"]').click();
  const others = (l, b, tol) => NAMES.filter((n) => n !== b).every((n) => Math.abs(l[n] - base[n]) <= tol);

  // S2 (a): mute bass
  await mute('bass'); await settle(2000);
  let l = await levels();
  ok('muting bass drops its measured level by >= 24 dB', base.bass - l.bass >= 24, 'bass ' + base.bass + ' -> ' + l.bass);
  ok('the other bands stay within 1 dB', others(l, 'bass', 1), JSON.stringify(l));
  // solo wins over mute
  await solo('bass'); await settle(2000);
  l = await levels();
  ok('solo bass beats the mute: bass is back within 1 dB', Math.abs(l.bass - base.bass) <= 1, JSON.stringify(l));
  ok('and every other band is >= 24 dB down', NAMES.filter((n) => n !== 'bass').every((n) => base[n] - l[n] >= 24), JSON.stringify(l));
  await solo('bass'); await settle(2000);
  l = await levels();
  ok('un-solo returns to the mute', base.bass - l.bass >= 24 && others(l, 'bass', 1), JSON.stringify(l));
  // mute at both ends and in the middle
  await mute('bass'); await mute('sub'); await mute('air'); await mute('mid'); await settle(2000);
  l = await levels();
  ok('sub, mid and air muted: those drop, bass/low-mid/presence stay', ['sub', 'mid', 'air'].every((n) => base[n] - l[n] >= 24) && ['bass', 'low-mid', 'presence'].every((n) => Math.abs(l[n] - base[n]) <= 1), JSON.stringify(l));
  // reset
  await page.locator('#ed-vis-reset').click(); await settle(2000);
  l = await levels();
  ok('Reset restores every band within 1 dB', NAMES.every((n) => Math.abs(l[n] - base[n]) <= 1) && await page.locator('#ed-vis-reset').isDisabled(), JSON.stringify(l));

  // pause freezes the bars; seeking moves the playhead
  await page.locator('#ed-play').click();
  await settle(1200);                        // a slow frame rate (software rendering) may need a frame or two after the pause event
  const f1 = await levels(), h1 = await page.evaluate(() => document.getElementById('ed-vis-head').style.left);
  await settle(1200);
  const f2 = await levels(), h2 = await page.evaluate(() => document.getElementById('ed-vis-head').style.left);
  ok('pause freezes the bars (still the played levels, not decayed to silence) and the playhead', JSON.stringify(f1) === JSON.stringify(f2) && h1 === h2 && NAMES.every((n) => Math.abs(f1[n] - base[n]) <= 2), h1 + ' ' + JSON.stringify(f1));
  const box = await page.locator('#ed-vis-wavebox').boundingBox();
  await page.mouse.click(box.x + box.width * 0.75, box.y + box.height / 2);
  await page.waitForFunction(() => { const v = parseFloat(document.getElementById('ed-vis-head').style.left); return v > 70 && v < 80; }, null, { timeout: 5000 });
  ok('clicking the waveform seeks: the playhead moves to ~75%', true, await page.evaluate(() => document.getElementById('ed-vis-head').style.left));
  ok('the seek bar and clock follow', /^1:0[3-9] \//.test(await page.locator('#ed-time').innerText()), await page.locator('#ed-time').innerText());
  // muting while paused is heard on resume and shown at once
  await mute('mid');
  await page.locator('#ed-play').click(); await settle(2000);
  l = await levels();
  ok('a mute set while paused applies when playing again', base.mid - l.mid >= 24 && others(l, 'mid', 1), JSON.stringify(l));
  // survives the 2 s editor poll: the same node, not rebuilt
  await settle(4500);
  ok('the section survives edRenderRight 2 s poll (same DOM node)', await page.evaluate(() => document.getElementById('ed-vis-body').__mark === 1));
  ok('and the mute is still shown pressed', (await page.locator('button[data-vis="mute"][data-band="mid"]').getAttribute('aria-pressed')) === 'true');

  // Try it goes through the same graph
  await page.locator('#ed-play').click();
  await page.locator('#ed-try').click();
  await page.waitForFunction(() => /Ready|plays/.test(document.getElementById('ed-try-status').textContent), null, { timeout: 40000 });
  await page.waitForFunction(() => /^0:0[1-9] \//.test(document.getElementById('ed-try-time').textContent), null, { timeout: 20000 });
  await settle(1500);
  l = await levels();
  ok('the Try-it draft (440 Hz) shows in the low-mid bar through the same analyser', l['low-mid'] > -45 && l.bass < -70, JSON.stringify(l));
  await page.locator('#ed-try-play').click();

  // (c) nothing is written, (d) leaving clears the state, Library Play sample still plays after the graph exists
  ok('no song or revision was created by watching', (await songs()) === songsBefore);
  await nav('library');
  await page.waitForSelector('#songs .track');
  await page.locator('#songs .track', { hasText: 'Six Tones' }).click();
  await page.locator('#pv-btn').click();
  await page.waitForFunction(() => /^0:0[1-9] \//.test(document.getElementById('pv-time').textContent), null, { timeout: 20000 });
  ok('Library "Play sample" still plays after the editor wrapped the element', true, await page.locator('#pv-time').innerText());
  await page.locator('#pv-btn').click();
  await nav('edit/ok-tones/1');
  await page.waitForSelector('#ed-vis-body:not([hidden])');
  ok('band state was cleared on leaving the view', (await page.locator('.vis-band[data-muted="true"], .vis-band[data-solo="true"]').count()) === 0);
  await page.locator('#ed-play').click(); await settle(2000);
  l = await levels();
  ok('and the band stage is a straight wire again (all six within 1 dB of the first reading)', NAMES.every((n) => Math.abs(l[n] - base[n]) <= 1), JSON.stringify(l));
  await page.screenshot({ path: '/opt/aw-workspace/.tmp/playwright/visual-editor.png' });
  return out.join('\n');
  } catch (e) { try { await page.screenshot({ path: '/opt/aw-workspace/.tmp/playwright/visual-editor-fail.png' }); } catch (_) {} throw new Error(String(e.message) + '\n--- so far ---\n' + out.join('\n')); }
}
