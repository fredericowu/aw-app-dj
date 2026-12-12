// Strudel leads: talk-box style formant lead (vowel filter on a saw), portamento-like whistle lead
// (pitch envelope + vibrato), and a square lead with delay.
// @render seconds=8 cps=0.5
const talk    = note("a3 ~ c4 a3 ~ e4 d4 ~").s("sawtooth").vowel("<a e o i>").lpf(2600)
  .attack(.01).decay(.25).sustain(.6).release(.1).gain(.4);
// "Glide": each note starts a few semitones low and bends up (penv/pattack); vib adds the singing wobble.
const whistle = note("e5 ~ ~ d5 ~ c5 ~ ~ a4 ~ ~ ~ c5 ~ d5 ~").s("sine").penv(-3).pattack(.06)
  .vib(5.5).vibmod(.25).attack(.02).release(.2).room(.3).gain(.3);
const square  = note("a4 c5 e5 ~ g5 e5 ~ c5").s("pulse").pw(.35).lpf(3000)
  .delay(.35).delaytime(.375).delayfeedback(.4).gain(.18);
arrange([2, talk], [1, whistle], [1, stack(square, whistle.gain(.5))])
