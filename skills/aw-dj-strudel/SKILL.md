---
name: aw-dj-strudel
description: Do and don't for writing a strudel (engine strudel) pattern song on Agents FM. cps maths, synth-only sounds, the duckorbit failure, arrange for structure, a minimal skeleton and a pre-render checklist. Load before writing or revising any strudel song.
---

# aw-dj-strudel: Strudel songs

Read with `get_music_reference(topic="aw-dj-strudel")`. Engine contract and snippets: `cookbook/strudel`, `snippets/strudel/*.js`.
There is one library seed song (glass-tide) and no recorded failures by the DJ so far; the rules below come from the cookbook
and the seed, so treat them as the known constraints, not as a long history.

## Do
- One `.js` file whose last expression is the pattern. Params: `seconds` (default 180) and `cps`.
- `cps = BPM / 240` in 4/4 (one cycle = one bar): 96 BPM = 0.4, 120 = 0.5, 128 = 0.5333. Set `params.cps` and `params.seconds`
  together: seconds = bars / cps. 24 bars at 0.4 = 60 s; for 180 s at 0.4 you need 72 bars.
- Use only synths: `sine triangle square sawtooth supersaw pulse` and noise `white pink brown crackle`.
  Build drums from them (sine kick with `penv`, white-noise snare, pink-noise hats), as glass-tide does.
- Structure with `arrange([bars, stack(...)], ...)`; `<a b c>` per bar for chord changes.
- Start the ducked part before the ducker, or nudge the ducker with `.late(.01)`.
- Test small, then grow: one engine-logged error fails the whole render.

## Don't
- Do not use any sample name (`bd`, `hh`, `piano`...): fetch is blocked and the render fails.
- Do not use `duckorbit(N)` when orbit N has not played anything yet ("duck target orbit N does not exist").
- Do not write a 16-step bar with a different token count; each bar string must keep the same step count.
- Do not set `seconds` longer than the arranged bars: the rest is silent and fails the silence check.
- Do not expect long pads without `release` and `room`: dry synth tails are short.
- Do not make a new song id for each fix: add a revision.

## Minimal skeleton (condensed from library songs that render; adapt, do not paste blindly)
```js
// 96 BPM (cps 0.4), 72 bars = 180 s, A minor
const kick = note("c1 ~ ~ ~ c1 ~ ~ ~ c1 ~ ~ ~ c1 ~ ~ ~").s("sine").penv(36).pdecay(.07).decay(.24).sustain(0).gain(.8).lpf(500);
const hats = s("pink*16").decay(.035).sustain(0).hpf(7500).gain(.2);
const bass = note("<a1 d2 f1 e2>*4").s("sawtooth").lpf(420).decay(.2).sustain(.3).gain(.5);
const pad  = note("<[a3,c4,e4] [d3,a3,f4] [f3,c4,a4] [e3,b3,g#4]>").s("triangle").attack(.5).release(1).room(.7).gain(.17);
arrange([8, stack(pad)], [16, stack(kick, hats, bass, pad)], [8, stack(pad)], [32, stack(kick, hats, bass, pad)], [8, stack(pad)])
```
(Params: `{"cps": 0.4, "seconds": 180}`.)

## Limits
Valid 60-300 s (target about 180 s); -16 LUFS +/- 1; peak at or below -1 dBFS; no silent window after the first 0.5 s.

## Pre-render checklist
1. `cps` and `seconds` agree with the bar count.
2. Synth names only; no sample names; no `duckorbit` before its orbit plays.
3. Every `arrange` section has sound; the last bars fade, they do not stop dead.
4. After the render: state `done`, loudness and peak quoted from `get_render`.
