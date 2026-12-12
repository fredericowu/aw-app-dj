// Strudel FX: noise riser, impact (downlifter boom + noise), sidechain ducking (duckorbit and a gain pump),
// plate-ish and room reverb, tempo-synced delay.
// @render seconds=8 cps=0.5
// GOTCHA: duckorbit(N) fails ("duck target orbit N does not exist") if the ducker fires before orbit N has played.
// Make the ducked part start first, or nudge the ducker with .late(.01).
const pad    = note("<[a2,e3,c4] [f2,c3,a3]>").s("supersaw").unison(4).lpf(1800).attack(.05).release(.4)
  .orbit(2).gain(.22);
const kick   = note("c1*4").s("sine").penv(36).pdecay(.06).decay(.3).sustain(0).gain(.8)
  .late(.01).duckorbit(2).duckattack(.18).duckdepth(.85);                    // sidechain: kick ducks orbit 2
// No-duck alternative: a gain pump on the pad, one dip per beat.
const pumped = pad.orbit(3).gain(saw.range(.05, .22).fast(4));
// Riser: noise with a slow attack and an opening high-pass sweep over one bar.
const riser  = s("white").attack(1.8).decay(.1).sustain(0).hpf(saw.range(400, 8000).slow(1)).gain(.2);
// Impact: low sine drop + noise burst with long room tail.
const impact = stack(note("c2").s("sine").penv(-24).pdecay(.6).decay(1.5).sustain(0).gain(.6),
                     s("white").decay(.4).sustain(0).lpf(3000).room(.8).size(.9).gain(.3));
// Reverb: room = send level, size = decay length. Small room vs long plate-like hall.
const stab   = note("~ [a3,c4,e4] ~ ~").s("sawtooth").lpf(2500).decay(.15).sustain(0);
const delayd = note("e5 ~ ~ ~ ~ ~ ~ ~").s("triangle").decay(.2).sustain(0)
  .delay(.5).delaytime(.375).delayfeedback(.45).gain(.3);                  // dotted 8th at 120 BPM = 0.375 s
arrange(
  [1, stack(pad, kick)],
  [1, stack(pumped, kick.duckorbit(3))],
  [1, stack(riser, stab.room(.25).size(.3).gain(.25), delayd)],
  [1, stack(impact, stab.room(.7).size(.95).gain(.25))]
)
