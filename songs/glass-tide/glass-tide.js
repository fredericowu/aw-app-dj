// Glass Tide: original Strudel piece. 96 bpm (cps 0.4), 24 bars = 60 s, A minor.
// Progression Am | Dm | F | E (harmonic-minor turnaround).
// Hook: a bell call-and-response (E5 ... C5 D5 answered by E5 ... C5 A4), thrown into a dotted-eighth echo.
// Groove: half-time snare on beat 3, 5-8-11 kick figure, swung sixteenth hats.
// Percussion is synthesized (sine kick, white-noise snare, pink-noise hats): no sample banks, nothing fetched.
const kick  = note("c1 ~ ~ ~ ~ c1 ~ ~ c1 ~ ~ c1 ~ ~ ~ ~").s("sine").penv(36).pdecay(.07).decay(.24).sustain(0).gain(.78).lpf(500);
const snare = s("~ ~ ~ ~ ~ ~ ~ ~ white ~ ~ ~ ~ ~ ~ white").decay(.16).sustain(0).hpf(1700).lpf(8500).gain("[.45 .18]").room(.25).size(.5);
const hats  = s("pink*16").decay(.035).sustain(0).hpf(7500).gain("[.22 .1 .16 .1]*4").swingBy(1/3, 4).pan(.62);
const open  = s("~ ~ ~ ~ ~ ~ pink ~ ~ ~ ~ ~ ~ ~ pink ~").decay(.16).sustain(0).hpf(6500).gain(.2).pan(.4);
const bass  = cat(
  note("a1 ~ ~ a1 ~ ~ a2 ~ ~ a1 ~ ~ ~ ~ ~ ~"),
  note("d2 ~ ~ d2 ~ ~ d3 ~ ~ d2 ~ ~ ~ ~ ~ ~"),
  note("f1 ~ ~ f1 ~ ~ f2 ~ ~ f1 ~ ~ ~ ~ ~ ~"),
  note("e2 ~ ~ e2 ~ ~ e3 ~ ~ e2 ~ ~ ~ ~ ~ ~")
).s("sawtooth").lpf(420).attack(.005).decay(.28).sustain(.35).gain(.5);
const pad   = note("<[a3,c4,e4,b4] [d3,a3,f4,c5] [f3,c4,a4,e5] [e3,b3,g#4,d5]>").s("triangle").attack(.5).release(1).lpf(1400).room(.7).size(.9).gain(.17);
const arp   = note("<[a4 e5 c5 e5] [a4 f5 d5 f5] [a4 f5 c5 f5] [g#4 e5 b4 e5]>*4").s("square").lpf(2300).decay(.11).sustain(0).delay(.35).delaytime(.46875).delayfeedback(.4).gain(.075);
const hook  = cat(
  note("~ e5 ~ ~ ~ ~ c5 d5 ~ ~ ~ ~ ~ ~ ~ ~"),
  note("~ e5 ~ ~ ~ ~ c5 a4 ~ ~ ~ ~ ~ ~ ~ ~")
).s("triangle").decay(.5).sustain(0).lpf(5000).delay(.55).delaytime(.46875).delayfeedback(.5).room(.35).size(.7).gain(.34);
const bell  = hook.add(note(12)).s("sine").gain(.1);
const roll  = s("white*<8 16>").decay(.05).sustain(0).hpf(2500).gain(saw.range(.08,.5).slow(2)).pan(.5);
const riser = s("pink").attack(2.4).decay(.1).sustain(0).release(.05).hpf(1500).lpf(9000).gain(.18).slow(2);
arrange(
  [4, stack(pad, hats.gain(.6), arp.gain(.04))],
  [4, stack(kick, snare, hats, bass, pad)],
  [4, stack(kick, snare, hats, open, bass, pad, hook, bell)],
  [2, stack(pad, roll, riser, kick.struct("x ~ ~ ~ x ~ ~ ~ x ~ ~ ~ x ~ ~ ~").gain(.5))],
  [6, stack(kick, snare, hats.fast(2).gain(.5), open, bass, pad, hook, bell, arp)],
  [4, stack(pad, bass.gain(.3), hook.gain(.7), hats.gain(.4))]
).postgain(.9)
