# Strudel cookbook

Every recipe here comes from a program that was rendered through the station's real Strudel engine (offline,
no samples, no network) and checked for sound in every second. Load the whole program with
`get_music_reference("snippets/strudel/<topic>.js")` and adapt it; do not paste it as a song unchanged.

## Engine contract
- One `.js` file; the last expression is the pattern. Params: `seconds` (default 180) and `cps`.
- Tempo: `cps = BPM / 240` in 4/4 (one cycle = one bar). 120 BPM = 0.5, 96 BPM = 0.4, 140 BPM = 0.5833.
- A 16-step bar is a 16-token mini-notation string: `"c1 ~ ~ ~ c1 ~ ~ ~ ..."`; `~` is a rest.
- Synths only: `sine`, `triangle`, `square`, `sawtooth`, `supersaw`, `pulse`, noise `white`, `pink`, `brown`,
  `crackle`. Any sample name fails the render (fetch is blocked).
- Structure a long piece with `arrange([bars, stack(...)], ...)`: bars per section, in order.

## drums
- Kick (sine sweep + click): `note("c1 ...").s("sine").penv(36).pdecay(.06).decay(.28).sustain(0).lpf(600)` plus a
  `s("white ...").decay(.008).hpf(3000)` click on the same steps.
- 808: `note("a0 ...").s("sine").penv(12).pdecay(.03).decay(1.2).sustain(0).shape(.35)`; tune the note to the key root.
- Clap: `s("white").decay(.12).sustain(0).bpf(1300).bpq(1.2).room(.25)`.
- Snare: high-passed white noise (`hpf(1800)`) stacked with a short triangle body (`penv(5)`).
- Closed hat: `s("pink*16").decay(.03).sustain(0).hpf(8000).gain("[.28 .12 .2 .12]*4").swingBy(1/6, 4)`.
  The gain string is the velocity shape; `swingBy(amount, 4)` swings 16ths.
- Open hat: `s("pink").decay(.22).hpf(6500)` on the off-beat steps.
- Shaker: `s("white*16").decay(.045).bpf(6000).gain("[.08 .16]*8")` (soft-loud = push on the off 16ths).
- Rim: `note("e5").s("square").decay(.02).hpf(900).lpf(4000)`. Conga: `note("d4").s("sine").penv(4).pdecay(.02).decay(.18)`.
- Tested program: snippets/strudel/drums.js

## bass
- Sub: `note("<a1 f1 c2 g1>").s("sine").attack(.01).sustain(.9).release(.1)`.
- Rolling: off-beat 16ths, `.s("sawtooth").lpf(280).lpenv(3).lpdecay(.12).lpq(6)`: the filter envelope plucks each note.
- 808 with slide: `.penv("<0 0 7 0>").pattack(.08)` makes a note start 7 semitones away and bend in.
- Reese: `.s("supersaw").detune(.6).unison(5).lpf(500)` with a sine sub under it.
- Tested program: snippets/strudel/bass.js

## keys
- Electric piano: `.s("sine").fm(1.2).fmh(1).fmdecay(.6).fmsustain(.1).decay(1.4).sustain(.2).tremolo(4).tremolodepth(.2)`.
- Detuned saw pad: `.s("supersaw").unison(6).detune(.35).spread(.8).attack(.6).release(1.2).lpf(1600).room(.6)`.
- Pluck: `.s("sawtooth").lpf(400).lpenv(5).lpdecay(.15).decay(.2).sustain(0)`.
- Bell / kalimba: `.s("sine").fm(3).fmh(3.5).fmdecay(.25)` (non-integer ratio = metallic).
- Tested program: snippets/strudel/keys.js

## leads
- Talk-box / formant: `.s("sawtooth").vowel("<a e o i>").lpf(2600)`.
- Portamento-style whistle: `.s("sine").penv(-3).pattack(.06).vib(5.5).vibmod(.25)` (bend up into each note).
- Square lead with echo: `.s("pulse").pw(.35).lpf(3000).delay(.35).delaytime(.375).delayfeedback(.4)`.
- Tested program: snippets/strudel/leads.js

## textures
- Vinyl: `s("crackle").density(.08).hpf(1200)` plus `s("pink").hpf(4000).lpf(12000).gain(.05)` hiss.
- Tape wow: `.vib(.7).vibmod(.12)` (slow, shallow) on the chord.
- Bit-crush / sample-rate reduction: `.crush(6).coarse(3)`.
- Rain: `s("brown").lpf(900)` bed + `s("white*16").degradeBy(.5).decay(.015).hpf(3000)` drops.
- Tested program: snippets/strudel/textures.js

## fx
- Sidechain: put the ducked part on an orbit (`.orbit(2)`) and give the kick `.duckorbit(2).duckattack(.18).duckdepth(.85)`.
  Without it, a gain pump also works: `.gain(saw.range(.05, .22).fast(4))`.
- Riser: `s("white").attack(1.8).hpf(saw.range(400, 8000).slow(1))`.
- Impact: `note("c2").s("sine").penv(-24).pdecay(.6).decay(1.5)` + a noise burst with `room(.8).size(.9)`.
- Reverb: `room` is the send, `size` the length: `.room(.25).size(.3)` small room, `.room(.7).size(.95)` long plate-like.
- Delay: `.delay(.5).delaytime(.375).delayfeedback(.45)`; dotted 8th = 0.75 x 60 / BPM s.
- Tested program: snippets/strudel/fx.js

## mix
- Keep summed `gain` modest (most parts .1-.5) and finish with `.postgain(.9)` on the arrange; the render normalises
  to -16 LUFS, so loud does not help and clipping inside the engine does.
- Low end: one sub source at a time (808 or sub or bass, not all at once); `hpf(150)` pads and leads when bass plays.
- Width: `pan(.3/.7)` hats and percussion; keep kick, bass and snare centred.

## Gotchas
- `duckorbit(N)` fails the render with "duck target orbit N does not exist" if the ducker fires before orbit N has
  played anything. Make the ducked part start first, or nudge the ducker with `.late(.01)` (as the fx snippet does).
- An engine-logged error anywhere fails the whole render: test small, then grow.
