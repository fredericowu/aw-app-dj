# SuperCollider (scsynth) cookbook

Engine: `song.py --out score.osc --seed N` builds SynthDefs with supriya and writes a binary OSC score; the render
runs `scsynth -N score.osc _ out.wav 44100 WAV float`. No sclang. Every recipe comes from a program rendered through
the real engine. Load one with `get_music_reference("snippets/scsynth/<topic>.py")`.

## Engine contract
- Each snippet carries a small score writer (`msg`, `bundle`, `new`, `write`): copy it. `new(name, t, group, **kw)`
  starts a synth; group 1 holds sources, group 2 (added after group 1) holds effects that read buses.
- `write(defs, end)` sends every SynthDef at time 0 and ends the score at `end` seconds (that is the length).
- Every source synth must free itself: the last `Line.kr(..., done_action=2)` ends it.
- supriya names differ from sclang: `midi_to_hz()` not `midicps`, `Line.kr(start=, stop=, duration=)`.

## drums
- Kick: `SinOsc.ar(XLine.kr(160, 46, .08)) * e * e` + a 5 ms high-passed noise click.
- 808: `(SinOsc.ar(XLine.kr(freq * 1.6, freq, .03)) * e * 2.2).tanh()`.
- Clap: `BPF.ar(WhiteNoise, 1300, rq .8)` gated by a 90 Hz square for 35 ms (the bursts) plus a tail.
- Snare: pitched `SinOsc` 300 to 170 Hz + `HPF.ar(WhiteNoise, 1800)`. Hat: `HPF` 7.8 kHz noise, dur .05 closed
  / .3 open. Shaker: `BPF` 6 kHz noise with a 30 ms fade-in. Rim: 1700 + 820 Hz. Conga: tuned sine through `LPF`.
- Swing: add `0.12 * step_len` to odd steps when computing times.
- Tested program: snippets/scsynth/drums.py

## bass
- Sub: sine with a short fade-in. Rolling: `RLPF.ar(Saw, XLine.kr(1600, 250, .12), rq .3)`.
- 808 with glide: pass `from_freq` (the previous note) and use `XLine.kr(from_freq, freq, .06)`.
- Reese: two saws 0.35 Hz apart through `LPF` 650 Hz plus a sine sub.
- Tested program: snippets/scsynth/bass.py

## keys
- EP: `SinOsc.ar(freq + SinOsc.ar(freq) * freq * XLine.kr(2.5, .4, .4))` + a 14x tine blip, 4.5 Hz tremolo.
- Pad: per side `LPF.ar(Saw(freq * .9954) + Saw(freq) * .5, 1400 + LFNoise2.kr(.3) * 300)` (detuned L/R).
- Pluck: `Pluck.ar(WhiteNoise, trigger=1, maximum_delay_time=.05, delay_time=1/freq, decay_time=1, coefficient=.3)`.
- Bell: FM ratio 3.5 with the index falling 3 to .01. All of them send to a `FreeVerb` bus synth in group 2.
- Tested program: snippets/scsynth/keys.py

## leads
- Talk-box: `Saw` into three `BPF`s at the vowel's formants (a: 730/1090/2440, e: 530/1840/2480, i: 270/2290/3010,
  o: 570/840/2410, u: 300/870/2240 Hz, approximate), one synth per note.
- Portamento whistle: one long synth, pitch control `note` smoothed by `Lag.kr(note, .12)`; change it with
  `/n_set <node> note <m>` events. Vibrato `SinOsc.kr(5.5) * .25 * Line.kr(0, 1, .6)`; `CombL` dotted-8th echo.
- Tested program: snippets/scsynth/leads.py

## textures
- Tape wow/flutter: `DelayC.ar(sig, .02, .005 + SinOsc.kr(.5) * .0025 + SinOsc.kr(7) * .00025)`.
- Crackle: `HPF.ar(Dust2.ar(9) * .4, 1200)` + quiet high-passed white noise.
- Bit-crush: `sig.round(2 ** (1 - bits))`; sample-rate reduction: `Latch.ar(sig, Impulse.ar(8000))`.
- Rain: `LPF.ar(BrownNoise, 900)` + `HPF.ar(Dust.ar(35), 2500)` into `FreeVerb`.
- Tested program: snippets/scsynth/textures.py

## fx
- Real sidechain: the kick also writes to a key bus; a `duck` synth in group 2 runs
  `Compander.ar(pad, control=key, threshold=.05, slope_above=.1, clamp_time=.002, relax_time=.18)`.
- Riser: `BPF.ar(WhiteNoise, XLine.kr(300, 9000, dur), rq .8) * up * up`.
- Impact: sine 120 to 35 Hz + a noise crack, sent to the reverb bus.
- Delay: `CombL.ar(s, 1, .375, 2)` left, `.5625` right (ping-pong feel). Reverb: `FreeVerb` room .3 small, .9 long.
- Tested program: snippets/scsynth/fx.py

## mix
- A master synth at the tail of group 2 with `HPF` 25 Hz and `Limiter.ar(level=.9)` (see the seed song Copper Wire)
  keeps float peaks sane; the render normalises loudness afterwards.
- Keep the sub and kick mono (same signal to both outputs); pan only percussion and leads.

## Gotchas
- `midicps` does not exist in supriya: use `.midi_to_hz()`.
- A synth reading a bus must be in a group that runs after the writers (group 2 here), or it reads silence.
