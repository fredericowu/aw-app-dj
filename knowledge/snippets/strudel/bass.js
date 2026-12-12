// Strudel basses: sub sine, rolling off-beat saw bass, 808 with slides (portamento by note pitch envelope).
// @render seconds=8 cps=0.5
const sub     = note("<a1 f1 c2 g1>").s("sine").attack(.01).decay(.2).sustain(.9).release(.1).gain(.7);
// Rolling bass: 16ths with the root on the off-beats, filter envelope gives the "pluck" per note.
const rolling = note("<[~ a1 a1 a2 ~ a1 a1 a1]*2 [~ f1 f1 f2 ~ f1 f1 f1]*2>").s("sawtooth")
  .lpf(280).lpenv(3).lpdecay(.12).lpq(6).decay(.14).sustain(.2).gain(.45);
// 808: long decay, light saturation; the slide is a negative pitch envelope into the next note.
const s808    = note("a1 ~ ~ ~ ~ ~ c2 ~ ~ ~ ~ ~ e1 ~ ~ ~").s("sine").penv("<0 0 7 0>").pattack(.08)
  .decay(1.1).sustain(0).shape(.4).lpf(900).gain(.55);
const reese   = note("<a1 f1>").s("supersaw").detune(.6).unison(5).lpf(500).gain(.35);   // detuned, phasey
arrange([1, sub], [1, rolling], [1, s808], [1, stack(reese, sub.gain(.4))])
