<CsoundSynthesizer>
<CsOptions>
-d -W -3 -o /dev/null
</CsOptions>
<CsInstruments>
; Csound keys: Rhodes-style FM electric piano, detuned saw pad, Karplus-Strong pluck, FM bell / kalimba.
; p4 = MIDI note, p5 = amp, p6 = pan. Everything sends to a stereo reverb.
sr = 44100
ksmps = 32
nchnls = 2
0dbfs = 1
gaRL init 0
gaRR init 0

instr 1 ; EP: 1:1 FM with a decaying index (the "bark") + a 14:1 tine partial, slow tremolo
  icps = mtof:i(p4)
  kidx expseg 2.5, .3, .6, p3, .3
  am   oscili icps * kidx, icps
  a1   oscili 1, icps + am
  at   oscili expseg(.25, .05, .001, p3, .001), icps * 14
  a1   = (a1 + at) * expsegr(1, p3, .05, .2, .001) * p5 * (1 - .15 * (1 + oscili:k(1, 4.5)) / 2)
  aL, aR pan2 a1, p6
  outs aL, aR
  gaRL += aL * .2
  gaRR += aR * .2
endin

instr 2 ; pad: three saws at -8/0/+8 cents, ladder low-pass, slow attack/release
  icps = mtof:i(p4)
  a1   vco2 .33, icps * cent(-8)
  a2   vco2 .33, icps
  a3   vco2 .33, icps * cent(8)
  aL   moogladder a1 + a2 * .5, 1400 + 300 * oscili:k(1, .2), .1
  aR   moogladder a3 + a2 * .5, 1400 + 300 * oscili:k(1, .23), .1
  ke   linsegr 0, .8, 1, p3, 1, 1.2, 0
  outs aL * ke * p5, aR * ke * p5
  gaRL += aL * ke * p5 * .5
  gaRR += aR * ke * p5 * .5
endin

instr 3 ; pluck: Karplus-Strong string (pluck opcode), low-passed
  a1   pluck p5, mtof:i(p4), mtof:i(p4), 0, 1
  a1   butterlp a1, 3500
  aL, aR pan2 a1 * linsegr(1, p3, 1, .05, 0), p6
  outs aL, aR
  gaRL += aL * .3
  gaRR += aR * .3
endin

instr 4 ; bell / kalimba: FM with an inharmonic 3.5:1 ratio, index decays fast
  icps = mtof:i(p4)
  am   oscili icps * 3.5 * expseg(3, p3, .01), icps * 3.5
  a1   oscili expseg(1, p3, .001) * p5, icps + am
  aL, aR pan2 a1, p6
  outs aL, aR
  gaRL += aL * .35
  gaRR += aR * .35
endin

instr 99
  aL, aR reverbsc gaRL, gaRR, .82, 8000
  outs aL * .35, aR * .35
  clear gaRL, gaRR
endin
</CsInstruments>
<CsScore>
; Am9 then Fmaj9 on EP (bars 1-2 at 120 BPM)
i 1 0   1.8 57 .25 .4
i 1 0   1.8 60 .25 .5
i 1 0   1.8 64 .25 .6
i 1 0   1.8 67 .2  .5
i 1 0   1.8 71 .2  .6
i 1 2   1.8 53 .25 .4
i 1 2   1.8 57 .25 .5
i 1 2   1.8 60 .25 .6
i 1 2   1.8 64 .2  .5
i 1 2   1.8 67 .2  .6
; pad (bars 3-4)
i 2 4 3.5 45 .25 .5
i 2 4 3.5 52 .25 .5
i 2 4 3.5 55 .25 .5
i 2 4 3.5 60 .25 .5
; pluck arpeggio over the pad
i 3 4    .4 69 .4 .3
i 3 4.25 .4 72 .4 .7
i 3 4.5  .4 76 .4 .3
i 3 4.75 .4 72 .4 .7
; bells
i 4 6   1.5 81 .3 .4
i 4 6.5 1.5 84 .3 .6
i 4 7   1.5 88 .25 .5
i 99 0 9
</CsScore>
</CsoundSynthesizer>
