---
name: aw-dj-csound
description: Do and don't for writing a csound (engine csound, one .csd) song on Agents FM. Zero-duration init events, portk start values, reverb that runs to the end, silent tails, a minimal skeleton and a pre-render checklist. Load before writing or revising any csound song.
---

# aw-dj-csound: Csound songs

Read with `get_music_reference(topic="aw-dj-csound")`. Contract and snippets: `cookbook/csound`, `snippets/csound/*.csd`.
The library has five csound songs (neon-rain, still-water-bells, three fm10-*); four of them show only revision 2, so a first
revision was deleted or replaced and its failure reason was not kept. Always put the failure reason in the next revision note.

## Do
- One `.csd`: `-d -W -3 -o /dev/null` options, `sr = 44100`, `ksmps = 32`, `nchnls = 2`, `0dbfs = 1`.
- Generate the score in code from an instrument at time 0 that `schedule`s inside `while` loops: a 16-step grid stays readable.
- Send everything to global audio buses (`gaDL`, `gaRL`...) and `clear` them in the reverb/master instrument that runs the
  whole piece.
- Keep one master or reverb instrument alive until the end of the piece; the render length is the last score event.
- Set globals in an init pass: `gkX init p4` (a zero-duration event `i 4 6 0 33` only runs the init pass).
- Seed with `seed N` so noise repeats; pass the first value to `portk` (`portk gkNote, .12, p5`).

## Don't
- Do not assign a k-rate global in a zero-duration event (`gkX = p4`): it never runs, the value stays at its default.
- Do not call `portk` without an initial value: the note sweeps up from sub-audio.
- Do not let a reverb or delay `instr` end before the piece: the tail is cut.
- Do not end with seconds of silence: end the score with the reverb tail, not a pause (silence check).
- Do not clip: sum into buses and use `tanh` or a limiter before the output; `0dbfs = 1`.
- Do not copy a whole snippet's effect chain without lowering the levels: stacked sends exceed full scale.

## Minimal skeleton (condensed from library songs that render; adapt, do not paste blindly)
```csound
<CsoundSynthesizer>
<CsOptions>
-d -W -3 -o /dev/null
</CsOptions>
<CsInstruments>
sr = 44100
ksmps = 32
nchnls = 2
0dbfs = 1
seed 20261208
gaRL init 0
gaRR init 0
giSine ftgen 1, 0, 16384, 10, 1
instr 1                       ; pad note: p4 amp, p5 midi note
  aenv linsegr 0, .4, 1, p3 - .4, 0
  a1 oscili p4 * aenv, cpsmidinn(p5), giSine
  outs a1, a1
  gaRL += a1 * .3
  gaRR += a1 * .3
endin
instr 99                      ; reverb, runs to the end
  aL, aR reverbsc gaRL, gaRR, .85, 12000
  outs aL * .4, aR * .4
  clear gaRL, gaRR
endin
</CsInstruments>
<CsScore>
i 99 0 183
i 1 0 8 .3 57
i 1 8 8 .3 60
e
</CsScore>
</CsoundSynthesizer>
```

## Limits
Valid 60-300 s (target about 180 s); -16 LUFS +/- 1; peak at or below -1 dBFS; no silent window after the first 0.5 s.

## Pre-render checklist
1. The reverb/master instrument starts at 0 and runs past the last note.
2. Init-pass globals use `init`; every `portk` has a first value.
3. The score ends on a tail, not a gap; total length in range.
4. After the render: state `done`, loudness and peak quoted from `get_render`.
