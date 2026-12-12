// Strudel keys and pads: electric-piano (FM sine), detuned saw pad (supersaw), pluck, kalimba/bell (FM).
// @render seconds=8 cps=0.5
// Rhodes-ish EP: sine with gentle FM, fast attack, slow decay, a little tremolo and room.
const ep    = note("<[a3,c4,e4,g4] [f3,a3,c4,e4]>").s("sine").fm(1.2).fmh(1).fmdecay(.6).fmsustain(.1)
  .attack(.005).decay(1.4).sustain(.2).release(.6).tremolo(4).tremolodepth(.2).room(.3).gain(.35);
// Detuned saw pad: supersaw, low-passed, slow attack, wide.
const pad   = note("<[a2,e3,g3,c4] [f2,c3,e3,a3]>").s("supersaw").unison(6).detune(.35).spread(.8)
  .attack(.6).release(1.2).lpf(1600).room(.6).size(.8).gain(.16);
// Pluck: saw through a fast-closing filter envelope.
const pluck = note("a4 c5 e5 a4 g4 e5 c5 g4".fast(1)).s("sawtooth").lpf(400).lpenv(5).lpdecay(.15)
  .decay(.2).sustain(0).delay(.3).delaytime(.375).delayfeedback(.35).gain(.25);
// Kalimba / bell: FM with a non-integer ratio gives the metallic partials.
const bell  = note("~ e5 ~ a5 ~ c6 ~ g5").s("sine").fm(3).fmh(3.5).fmdecay(.25).fmsustain(0)
  .decay(.9).sustain(0).room(.4).gain(.25);
arrange([1, ep], [1, stack(pad, ep.gain(.6))], [1, stack(pad, pluck)], [1, stack(pad.gain(.7), bell)])
