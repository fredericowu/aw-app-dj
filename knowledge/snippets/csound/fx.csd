<CsoundSynthesizer>
<CsOptions>
-d -W -3 -o /dev/null
</CsOptions>
<CsInstruments>
; Csound FX: sidechain ducking (kick writes a duck envelope the pad reads), noise riser, impact, room vs plate-ish
; reverb (reverbsc feedback = length), tempo-synced delay. 120 BPM.
sr = 44100
ksmps = 32
nchnls = 2
0dbfs = 1
gkDuck init 1
gaRev  init 0
gaDel  init 0

instr 1 ; kick that also triggers the duck: gain dips to 0.2 and recovers over ~200 ms
  a1  oscili expseg(1, p3, .001), expseg(150, .04, 55, p3, 45)
  outs a1 * .8, a1 * .8
  gkDuck = linseg:k(.2, .2, 1)
endin

instr 2 ; pad read through the duck gain (sidechain)
  a1  vco2 .1, mtof:i(45)
  a1 += vco2(.1, mtof:i(52))
  a1 += vco2(.1, mtof:i(57))
  a1  moogladder a1, 1600, .1
  kd  port gkDuck, .005
  outs a1 * kd, a1 * kd
endin

instr 3 ; riser: noise band-pass sweeping 300 Hz -> 9 kHz with a squared volume ramp
  kf  expseg 300, p3, 9000
  a1  butterbp noise(1, 0), kf, kf * .5
  kv  linseg 0, p3, 1
  a1  = a1 * kv * kv * .8
  outs a1, a1
  gaRev += a1 * .3
endin

instr 4 ; impact: sub drop 120 -> 35 Hz + noise crack, into the long reverb
  a1  oscili expseg(1, p3, .001), expseg(120, .4, 35, p3, 30)
  an  butterlp noise(1, 0), 4000
  a1  = a1 + an * expseg(.6, .05, .001, p3, .001)
  outs a1 * .8, a1 * .8
  gaRev += a1 * .5
endin

instr 5 ; stab into the delay send (p4 = reverb send)
  a1  vco2 .3, mtof:i(69)
  a1  butterlp a1, 2500
  a1  = a1 * expseg(1, p3, .001)
  outs a1, a1
  gaDel += a1
  gaRev += a1 * p4
endin

instr 98 ; tempo-synced delay: dotted 8th = 0.375 s at 120 BPM, 40% feedback, ping-pong by offset
  aL  delayr 1
  aT  deltap .375
      delayw gaDel + aT * .4
  aR  delayr 1
  aT2 deltap .5625
      delayw gaDel * .7 + aT2 * .35
  outs aT * .5, aT2 * .5
  clear gaDel
endin

instr 99 ; reverb: feedback .5 = small room, .9 = long plate-ish hall (p4)
  aL, aR reverbsc gaRev, gaRev, p4, 9000
  outs aL * .5, aR * .5
  clear gaRev
endin
</CsInstruments>
<CsScore>
i 2 0 4
i 1 0 .4
i 1 .5 .4
i 1 1 .4
i 1 1.5 .4
i 1 2 .4
i 1 2.5 .4
i 1 3 .4
i 1 3.5 .4
i 3 4 2
i 5 6 .2 .1
i 4 6.5 2
i 98 0 9
i 99 0 9 .9
</CsScore>
</CsoundSynthesizer>
