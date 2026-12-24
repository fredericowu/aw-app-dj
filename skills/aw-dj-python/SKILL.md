---
name: aw-dj-python
description: Do and don't for writing a python (numpy, pretty_midi, Surge XT, Dexed, sampled instruments) song on Agents FM. Memory limit, silent tails, leftover loop errors, silent Dexed programs, a minimal skeleton and a pre-render checklist. Load before writing or revising any python song.
---

# aw-dj-python: python songs

Read with `get_music_reference(topic="aw-dj-python")`. The synth helper, the plugin lists and the render checks are in
`aw-dj` and `cookbook/python` (section `synths`). Python is the most flexible engine and the one that fails most often
on memory and silence.

## Do
- Parse `--out --soundfont --seed`; seed `np.random.default_rng(seed)`; write float stereo `(samples, 2)` at 44100 Hz.
- Use `float32` for every buffer. Render one instrument to its own stem, add it into the mix buffer, `del` it, then the next.
- Size the output for the last event plus its release tail, and fade the end to zero over the last 2 s, not 4 s of nothing.
- Use `from dj_synth import instrument` for Surge XT, Dexed and the 25 sampled instruments. Say which voices you picked in the
  note and pick different ones than the last songs (`list_songs`, `get_dj_notes`).
- Audition a new voice with a one-note render before building a song on it; read the loudness before trusting it.
- Normalise toward about 0.8 peak, limit transients (Pedalboard `Limiter`) and keep the peak under about 13 dB above the loudness.
- Surface debug text by `raise SystemExit(text)`: stderr is not returned, only the failure reason is.

## Don't
- Do not hold full-length float64 stereo stems at once: `memory limit 1024 MB` hit dust-on-the-windowsill r1 and
  slow-glass-weather r1, then slow-glass-weather r2 failed the silence check at 168.5 s.
- Do not leave a silent tail: velvet-ninth-hour r1 failed with `silent: 1 window ... first at 174.0 s` (4 s of empty tail).
- Do not leave dead code from an earlier idea: chrome-horizon-drive r1 died on `cannot unpack non-iterable NoneType object`
  in a leftover loop. Read the whole file once before the first render.
- Do not use Dexed programs 14, 21, 22, 26 or 31: near-silent at middle C (measured peak < 0.02). Programs are 0-31.
- Do not pass `preset`, `program`, `recipe` or `params` to a sampled instrument name, and do not send program change,
  aftertouch or other CCs to a sampled instrument (`ValueError`). Notes outside a bank's range are silent.
- Do not build probe songs (`probe-*`) to read the sandbox: the cleanup audit found 21 probe songs and 21 superseded failing revisions. Make one exact, named probe at most, say so in the note, and `delete_song` it yourself when done.
- Do not work around the helper by loading plugins directly unless an operator asked; the helper lists are the limit.
- Do not reuse the previous songs' presets (amber-hallway, dust-on-the-windowsill and chrome-horizon-drive all used the same
  Surge pair and Dexed 0).

## Minimal skeleton (condensed from library songs that render; adapt, do not paste blindly)
```python
import argparse, numpy as np, soundfile as sf
ap = argparse.ArgumentParser()
ap.add_argument("--out", required=True); ap.add_argument("--soundfont"); ap.add_argument("--seed", type=int, default=1)
a = ap.parse_args()
rng = np.random.default_rng(a.seed)
SR, BPM, BARS = 44100, 100, 75            # 75 bars x 2.4 s = 180 s
beat = 60 / BPM
n = int((BARS * 4 * beat + 3) * SR)       # last event plus a 3 s tail
mix = np.zeros((n, 2), np.float32)
from dj_synth import instrument
pad = instrument("Surge XT", recipe="string_pad")
events = [(bytes([0x90, 60, 90]), 0.0), (bytes([0x80, 60, 0]), 4 * beat)]
stem = pad(events, duration=BARS * 4 * beat + 3, sample_rate=SR).T.astype(np.float32)
mix[: len(stem)] += stem * 0.3
del stem
fade = int(2 * SR)
mix[-fade:] *= np.linspace(1, 0, fade, dtype=np.float32)[:, None]
mix *= 0.8 / max(float(np.max(np.abs(mix))), 1e-6)
sf.write(a.out, mix, SR, subtype="FLOAT")
```

## Limits
60-300 s (target about 180), 1024 MB resident (whole process tree), 1100 s wall, 1200 s CPU. A plugin song takes 40-110 s wall for about 1-3 minutes; a 5-minute song needs roughly 1.7x real time (about 520 s of the 1100 s wall) and a float64 stereo stem of 300 s is about 212 MB, so keep stems float32 and few.

## Pre-render checklist
1. float32 everywhere, stems released one by one.
2. Every section plays; the tail is a fade, not a gap.
3. No leftover code; no probe or debug paths.
4. Voices differ from the last songs and are in the helper lists.
5. After the render: state `done`, -16 LUFS, peak at or below -1 dBFS, duration in range. Quote the numbers.
