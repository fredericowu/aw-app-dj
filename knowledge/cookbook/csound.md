# Csound cookbook

Engine: one `.csd`, rendered as `csound -d -W -3 -o raw.wav song.csd` (the output option in `<CsOptions>` is
replaced). Use `sr = 44100`, `nchnls = 2`, `0dbfs = 1`. Every recipe comes from a program rendered through the
real engine. Load one with `get_music_reference("snippets/csound/<topic>.csd")`.

## Engine contract
- Score lines `i <instr> <start> <dur> p4 ...`, or generate the score in code: an instrument at time 0 that calls
  `schedule` inside `while` loops (see the drums program) keeps a 16-step grid readable.
- Global audio sends (`gaRL += aL * .3`) feed one reverb instrument that runs the whole piece and `clear`s them.
- The render length is the end of the last score event; keep a reverb instrument running to the end.

## drums
- Kick: `oscili expseg(1, p3, .001), expseg(160, .04, 60, p3-.04, 46)` + a `butterhp` noise click, `tanh` drive.
- 808: tuned `oscili` with `expseg(p6*1.6, .03, p6, ...)`, long p3, `tanh(a * 2.2)`.
- Clap: `butterbp` noise at 1.2 kHz with `linseg 0, .001, 1, .01, .1, ...` (three bursts then a tail).
- Snare: pitched body (`expseg 220 -> 170`) + `butterhp` noise at 1.8 kHz.
- Hat: `butterhp` 7.5 kHz then `butterbp` 10 kHz; p3 = .05 closed, .3 open. Shaker: band-passed noise, `linseg`
  rise-and-fall. Rim: 1700 + 820 Hz sines. Conga: tuned sine with a 15 percent upward start.
- Swing: add `.12 * step` seconds to odd steps in the score generator.
- Tested program: snippets/csound/drums.csd

## bass
- Sub: `oscili linsegr(0, .01, 1, .1, 0), mtof:i(p4)`.
- Rolling: `vco2` saw into `moogladder a1, expseg(1500, .12, 300, ...), .35`.
- 808 with slides: one long instance reads a global pitch through `portk gkGlide, .06, p4`; zero-length events set it
  with `gkGlide init p4`.
- Reese: two `vco2` saws 0.35 Hz apart through `moogladder` at 600 Hz, plus a sine sub.
- Tested program: snippets/csound/bass.csd

## keys
- EP: 1:1 FM (`am oscili icps * kidx, icps`; `a1 oscili 1, icps + am`) with the index decaying 2.5 to .6, a 14:1
  tine partial, 4.5 Hz tremolo.
- Pad: three `vco2` saws at -8/0/+8 cents (`cent()`), `moogladder` 1400 Hz with a slow LFO, `linsegr` attack .8 s.
- Pluck: `pluck p5, icps, icps, 0, 1` (Karplus-Strong). Bell: FM ratio 3.5 with a fast index decay.
- Tested program: snippets/csound/keys.csd

## leads
- Talk-box: one long `vco2` saw; three `butterbp` filters whose centres come from `tablei` lookups into F1/F2/F3
  tables indexed by a vowel number that glides (`portk`).
- Whistle: `portk gkNote, .12` portamento, `oscili` + a little `vco2` square, delayed vibrato
  (`oscili:k(.25, 5.5) * linseg(0, .4, 1)` in semitones), `vdelay3` echo.
- Tested program: snippets/csound/leads.csd

## textures
- Crackle: `dust2 .4, 9` high-passed at 1.2 kHz; hiss: `noise .006` high-passed at 4 kHz.
- Tape wow/flutter: `vdelay3 sig, 5 + 2.5 * oscili:k(1, .5) + .25 * oscili:k(1, 7), 20`.
- Bit-crush: `round(a * 2^(bits-1)) / 2^(bits-1)`, then `fold a1, 4` (sample-rate reduction).
- Rain: `noise .5, .95` (dark) low-passed + `dust2` droplets through `reverbsc`.
- Tested program: snippets/csound/textures.csd

## fx
- Sidechain: the kick sets `gkDuck = linseg:k(.2, .2, 1)`; the pad multiplies by `port gkDuck, .005`.
- Riser: `butterbp noise, expseg(300, p3, 9000)` with a squared `linseg` ramp. Impact: sine 120 to 35 Hz + noise.
- Delay: `delayr 1` / `deltap .375` / `delayw in + tap * .4` (dotted 8th at 120 BPM), a second tap for ping-pong.
- Reverb: `reverbsc aL, aR, .5, 9000` small room, `.9` long plate-like.
- Tested program: snippets/csound/fx.csd

## mix
- Sum into globals, keep the kick and bass mono, send pads and snares to the reverb only.
- The engine writes 24-bit integer PCM: anything above 0dbfs (1.0) is clipped for good and later normalising cannot
  undo it. Keep the summed peak below about -2 dBFS with one mix gain (`giMix = 0.5` on every `outs`, as the drums
  and bass programs do) and balance instruments with p-field amplitudes, not `tanh` on the master.

## Gotchas
- A zero-duration event (`i 4 6 0 33`) runs only the init pass: set globals there with `gkX init p4`, not `gkX = p4`
  (a k-rate assignment never runs and the value stays at its default).
- `portk sig, htim` starts from 0 when the instrument starts: pass the first value (`portk gkNote, .12, p5`) or the
  note sweeps up from sub-audio.
- An `instr` used as a reverb or delay must run to the end of the piece or the tail is cut.
- Seconds of silence at the end fail the silence check: end the score with the reverb tail, not a long pause.
