// Offline Strudel render (AGPL-3.0, see LICENSE in this directory).
//   node render.mjs <composition.js> <out.wav> <seconds> <cps> <seed>
// Never fetches anything: every fetch() is rejected loudly, so a pattern that
// wants a remote sample fails instead of rendering silence. Any engine-logged
// error fails the render.
import { readFileSync, writeFileSync } from 'node:fs';
import * as wa from 'node-web-audio-api';
const [, , compPath, outPath, seconds = '180', cps = '0.4', seed = '1'] = process.argv;
// Deterministic: a seeded PRNG replaces Math.random (noise buffers, reverb impulses) so repeated renders agree.
let _s = Number(seed) | 0 || 0x9e3779b9;
Math.random = () => { _s |= 0; _s = (_s + 0x6d2b79f5) | 0; let t = Math.imul(_s ^ (_s >>> 15), 1 | _s); t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };
const failed = [];
for (const k of ['log', 'error', 'warn']) { const o = console[k].bind(console); console[k] = (...a) => { const t = a.join(' '); if (/error/i.test(t)) failed.push(t); o(...a); }; }
globalThis.fetch = async (u) => { throw new Error(`network blocked by harness: ${u}`); };
for (const [k, v] of Object.entries(wa)) globalThis[k] ??= v;
Object.assign(globalThis, {
  // Strudel creates its render context itself; hide suspend() so it takes the preload-then-startRendering path.
  OfflineAudioContext: class { constructor(ch, len, sr) { const c = new wa.OfflineAudioContext(ch, len, sr); if (!globalThis.__lastOffline || c.length >= globalThis.__lastOffline.length) globalThis.__lastOffline = c; /* the longest is the render ctx, not reverb scratch ctxs */ c.suspend = undefined; c.close ??= async () => {}; return c; } },
  // @strudel/webaudio keeps a module-level context; hand it the render context or send-effect (room, delay) gains land in a foreign one.
  AudioContext: class { constructor() { return globalThis.__lastOffline ?? new globalThis.OfflineAudioContext(2, 44100, 44100); } },
  AudioWorkletNode: wa.AudioWorkletNode, AudioBuffer: wa.AudioBuffer, BaseAudioContext: wa.BaseAudioContext, AudioNode: wa.AudioNode, GainNode: wa.GainNode,
});
let captured = null; const blobs = new Map();
globalThis.URL.createObjectURL = (b) => { const k = `blob:${blobs.size}`; blobs.set(k, b); return k; };
globalThis.URL.revokeObjectURL = () => {};
globalThis.document = { body: { appendChild() {}, removeChild() {} }, addEventListener() {}, removeEventListener() {}, dispatchEvent() { return true; },
  location: { href: 'http://localhost/', search: '', hash: '' },
  createElement: () => ({ click() { captured = this.href; }, set href(v) { this._h = v; }, get href() { return this._h; } }) };
globalThis.addEventListener ??= () => {}; globalThis.removeEventListener ??= () => {}; globalThis.dispatchEvent ??= () => true; globalThis.window ??= globalThis;
const core = await import('@strudel/core'); const mini = await import('@strudel/mini');
const tonal = await import('@strudel/tonal'); const webaudio = await import('@strudel/webaudio');
const { transpiler } = await import('@strudel/transpiler');
const sd = await import('superdough'); sd.registerSynthSounds();
await core.evalScope(core, mini, tonal, webaudio);
const { output } = transpiler(readFileSync(compPath, 'utf8'), { wrapAsync: false });
const pattern = new Function(output)();
// renderPatternAudio takes cycles, not seconds.
await webaudio.renderPatternAudio(pattern, Number(cps), 0, Number(seconds) * Number(cps), 44100, 32, false, 'x');
if (failed.length) { console.error(`render failed: ${failed.length} engine error(s)`); process.exit(1); }
if (!captured) { console.error('render failed: no render output'); process.exit(1); }
writeFileSync(outPath, Buffer.from(await blobs.get(captured).arrayBuffer()));
console.log(`wrote ${outPath}`);
