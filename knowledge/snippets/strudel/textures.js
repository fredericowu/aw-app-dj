// Strudel textures: vinyl crackle, tape wow (slow vibrato), bit-crush/sample-rate reduction, rain/noise beds.
// @render seconds=8 cps=0.5
const crackle = s("crackle").density(.08).hpf(1200).gain(.35);              // sparse vinyl clicks
const hiss    = s("pink").hpf(4000).lpf(12000).gain(.05);                    // vinyl/tape hiss floor
// Tape wow: slow, shallow vibrato on a chord (vib in Hz, vibmod in semitones).
const wobbly  = note("<[a3,c4,e4,g4] [d3,f3,a3,c4]>").s("sine").fm(1).fmh(1).vib(.7).vibmod(.12)
  .lpf(3500).decay(1.8).sustain(.3).gain(.3);
// Bit-crush (crush = bits) and sample-rate reduction (coarse = hold factor): lo-fi grit.
const crushed = wobbly.crush(6).coarse(3).gain(.25);
// Rain: brown noise low bed + filtered white noise drops.
const rain    = stack(s("brown").lpf(900).gain(.25),
                      s("white*16").degradeBy(.5).decay(.015).sustain(0).hpf(3000).gain(.08));
arrange([1, stack(wobbly, crackle, hiss)], [1, stack(crushed, crackle)], [2, stack(rain, wobbly.gain(.5))])
