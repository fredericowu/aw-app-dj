---
name: aw-dj-scsynth
description: Do and don't for writing a scsynth (SuperCollider offline score from python with supriya) song on Agents FM. midi_to_hz and bus groups, self-freeing synths, score length, a minimal skeleton and a pre-render checklist. Load before writing or revising any scsynth song.
---

# aw-dj-scsynth: SuperCollider scores

Read with `get_music_reference(topic="aw-dj-scsynth")`. Contract, snippets and the score writer: `cookbook/scsynth`,
`snippets/scsynth/*`. There is one library song (copper-wire) and no DJ failures recorded yet; these rules come from the
cookbook and the seed.

## Do
- `song.py` writes a binary OSC score (`--out score.osc --seed N`); no sclang, no Qt. Copy the small score writer
  (`msg`, `bundle`, `new`, `write`) from a snippet unchanged.
- Build SynthDefs with `from supriya import synthdef` and `supriya.ugens`. Source group 1, effects group 2 (added after 1).
- Make every source synth free itself: the last `Line.kr(..., done_action=2)` ends it, or the node count grows forever.
- `write(defs, end)` sends every SynthDef at time 0 and ends the score at `end` seconds: set `end` to the music plus a 1.6 s tail.
- Use `.midi_to_hz()` and keyword arguments (`Line.kr(start=, stop=, duration=)`, `SinOsc.ar(frequency=)`).
- Seed Python's `random.Random(seed)` so the score repeats.

## Don't
- Do not use sclang names: `midicps` does not exist in supriya (use `.midi_to_hz()`).
- Do not put a bus reader (reverb, delay) in group 1 or before its writers: it reads silence.
- Do not leave synths running: no `done_action=2` means a growing node count and a memory blow-up.
- Do not make the end time shorter than the last note's release; the silence check fails on a gap and the fade needs room.
- Do not start from scratch each fix: add a revision with the exact traceback in the note.

## Minimal skeleton (condensed from library songs that render; adapt, do not paste blindly)
Start from `snippets/scsynth/drums.py` (it carries the score writer), then keep this shape:
```python
import argparse, random
from supriya import synthdef
from supriya.ugens import Line, Out, SinOsc, XLine
ap = argparse.ArgumentParser(); ap.add_argument("--out", required=True); ap.add_argument("--seed", type=int, default=1)
args = ap.parse_args(); rnd = random.Random(args.seed)
BPM = 96.0; BAR = 60 / BPM * 4; NBARS = 45     # 45 bars = 180 s
TOTAL = NBARS * BAR + 1.6

@synthdef()
def kick(amp=0.9):
    f = XLine.kr(start=190.0, stop=46.0, duration=0.1)
    e = Line.kr(start=1, stop=0, duration=0.42, done_action=2)
    s = SinOsc.ar(frequency=f) * e * e * amp
    Out.ar(bus=0, source=[s, s])
# then: write(defs, TOTAL) with new("kick", t, 1, amp=0.9) for each hit (writer from the snippet)
```

## Limits
Valid 60-300 s of score (target about 180 s); -16 LUFS +/- 1; peak at or below -1 dBFS; the offline render is `scsynth -N`.

## Pre-render checklist
1. Every source synth frees itself; effects sit in group 2.
2. No sclang-only names; keyword arguments throughout.
3. `end` covers the last release and reverb tail.
4. After the render: state `done`, loudness and peak quoted from `get_render`.
