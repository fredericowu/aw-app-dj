// Strudel drum kit, synthesized (no samples): kick, 808, clap, snare, closed/open hat, shaker, rim, conga.
// @render seconds=8 cps=0.5
// cps 0.5 = 1 bar per 2 s = 120 BPM in 4/4 (cps = BPM / 240). One cycle = one bar of 16 steps.
const kick   = note("c1 ~ ~ ~ c1 ~ ~ ~ c1 ~ ~ ~ c1 ~ ~ ~").s("sine").penv(36).pdecay(.06)   // pitch sweep ~3 oct down
  .decay(.28).sustain(0).lpf(600).gain(.85);
const click  = s("white ~ ~ ~ white ~ ~ ~ white ~ ~ ~ white ~ ~ ~").decay(.008).sustain(0).hpf(3000).gain(.25);
const k808   = note("a0 ~ ~ ~ ~ ~ ~ a0 ~ ~ a0 ~ ~ ~ ~ ~").s("sine").penv(12).pdecay(.03)    // long tuned boom
  .decay(1.2).sustain(0).shape(.35).gain(.6);
const clap   = s("~ ~ ~ ~ white ~ ~ ~ ~ ~ ~ ~ white ~ ~ ~").decay(.12).sustain(0)
  .bpf(1300).bpq(1.2).room(.25).size(.4).gain(.6);                                       // band-passed noise burst
const snare  = stack(
  s("~ ~ ~ ~ white ~ ~ ~ ~ ~ ~ ~ white ~ ~ ~").decay(.17).sustain(0).hpf(1800).gain(.45),
  note("~ ~ ~ ~ g3 ~ ~ ~ ~ ~ ~ ~ g3 ~ ~ ~").s("triangle").penv(5).pdecay(.03).decay(.09).sustain(0).gain(.35));
const chat   = s("pink*16").decay(.03).sustain(0).hpf(8000).gain("[.28 .12 .2 .12]*4").swingBy(1/6, 4).pan(.6);
const ohat   = s("~ ~ pink ~ ~ ~ pink ~ ~ ~ pink ~ ~ ~ pink ~").decay(.22).sustain(0).hpf(6500).gain(.18).pan(.4);
const shaker = s("white*16").decay(.045).sustain(0).bpf(6000).bpq(1.5).gain("[.08 .16]*8").pan(.3);
const rim    = note("~ ~ ~ e5 ~ ~ e5 ~ ~ ~ ~ ~ ~ e5 ~ ~").s("square").decay(.02).sustain(0).hpf(900).lpf(4000).gain(.18).pan(.7);
const conga  = note("~ ~ d4 ~ ~ ~ a3 a3 ~ ~ d4 ~ a3 ~ ~ ~").s("sine").penv(4).pdecay(.02)
  .decay(.18).sustain(0).gain("[.3 .2]*8").pan(.25);
arrange(
  [1, stack(kick, click, chat)],
  [1, stack(kick, click, clap, chat, ohat, shaker)],
  [1, stack(k808, snare, chat.fast(2).gain(.6))],
  [1, stack(kick, click, clap, chat, ohat, rim, conga)]
)
