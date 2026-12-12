<CsoundSynthesizer>
<CsOptions>
-d -W -3 -o /dev/null
</CsOptions>
<CsInstruments>
; Csound drum kit, all synthesis: kick (sine sweep + click), 808, clap, snare, closed/open hat, shaker, rim, conga.
; 120 BPM, one score line per hit, p4 = velocity 0..1, p5 = pan 0..1. Sends to a shared reverb (instr 99).
sr = 44100
ksmps = 32
nchnls = 2
0dbfs = 1
giMix = 0.5     ; one mix gain on every output: integer PCM output clips at full scale, keep peaks below it
seed 7
gaRL init 0
gaRR init 0

instr 1 ; kick: pitch sweep 160 -> 48 Hz, exponential amp decay, short noise click, soft clip
  kf  expseg 160, 0.04, 60, p3-0.04, 46
  a1  oscili expseg(1, p3, 0.001), kf
  ac  butterhp noise(1, 0), 3000
  a1  = tanh((a1 + ac * expseg(0.4, 0.004, 0.001, p3, 0.001)) * 1.5) * p4
  outs (a1) * giMix, (a1) * giMix
endin

instr 2 ; 808: tuned sine (p6 Hz) with a fast pitch drop and long decay, saturated
  kf  expseg p6 * 1.6, 0.03, p6, p3, p6 * 0.98
  a1  oscili expseg(1, p3, 0.001), kf
  a1  = tanh(a1 * 2.2) * 0.7 * p4
  outs (a1) * giMix, (a1) * giMix
endin

instr 3 ; clap: three noise bursts 11 ms apart then a tail, band-passed around 1.2 kHz
  an  noise 1, 0
  ae  linseg 0, .001, 1, .01, .1, .001, 1, .01, .1, .001, 1, .01, .3, p3-.034, 0
  a1  butterbp an * ae, 1200, 900
  aL, aR pan2 a1 * p4 * 1.6, p5
  outs (aL) * giMix, (aR) * giMix
  gaRL += aL * .3
  gaRR += aR * .3
endin

instr 4 ; snare: pitched body + high-passed noise
  ab  oscili expseg(.6, .08, .001, p3, .001), expseg(220, .03, 170, p3, 160)
  an  butterhp noise(1, 0), 1800
  a1  = (ab + an * expseg(.7, p3, .001)) * p4
  aL, aR pan2 a1, p5
  outs (aL) * giMix, (aR) * giMix
  gaRL += aL * .25
  gaRR += aR * .25
endin

instr 5 ; hat: p3 sets closed (~0.05) or open (~0.35); high band of noise
  a1  butterhp noise(1, 0), 7500
  a1  butterbp a1, 10000, 6000
  a1  = a1 * expseg(1, p3, .001) * p4 * 1.3
  aL, aR pan2 a1, p5
  outs (aL) * giMix, (aR) * giMix
endin

instr 6 ; shaker: soft-attack noise grain
  a1  butterbp noise(1, 0), 6000, 3000
  a1  = a1 * linseg(0, p3 * .4, 1, p3 * .6, 0) * p4
  aL, aR pan2 a1, p5
  outs (aL) * giMix, (aR) * giMix
endin

instr 7 ; rim: two short sine partials
  a1  = (oscili(1, 1700) + oscili(.5, 820)) * expseg(1, p3, .001) * p4 * .5
  aL, aR pan2 a1, p5
  outs (aL) * giMix, (aR) * giMix
endin

instr 8 ; conga: pitched membrane (p6 Hz), slight upward start
  a1  oscili expseg(1, p3, .001), expseg(p6 * 1.15, .01, p6, p3, p6)
  aL, aR pan2 a1 * p4 * .6, p5
  outs (aL) * giMix, (aR) * giMix
endin

instr 99 ; shared reverb send
  aL, aR reverbsc gaRL, gaRR, .7, 9000
  outs aL * .3 * giMix, aR * .3 * giMix
  clear gaRL, gaRR
endin

instr 100 ; score writer: a 16-step pattern per instrument, 4 bars at 120 BPM with 16th swing
  iStep = 60 / 120 / 4
  iSw   = .12 * iStep
  ibar  = 0
  while ibar < 4 do
    istep = 0
    while istep < 16 do
      it = ibar * 16 * iStep + istep * iStep + (istep % 2 == 1 ? iSw : 0)
      if istep % 4 == 0 then
        schedule 1, it, .45, (istep == 0 ? 1 : .85), .5
      endif
      if ibar > 0 && (istep == 4 || istep == 12) then
        schedule (ibar == 2 ? 4 : 3), it, .25, .7, .5
      endif
      schedule 5, it, (istep % 4 == 2 ? .3 : .05), (istep % 4 == 2 ? .25 : (istep % 2 == 0 ? .35 : .18)), .65
      if ibar > 0 then
        schedule 6, it, .07, (istep % 2 == 1 ? .25 : .1), .3
      endif
      if ibar == 3 && (istep == 3 || istep == 6 || istep == 13) then
        schedule 7, it, .05, .5, .2
      endif
      if ibar == 3 && (istep == 2 || istep == 7 || istep == 10) then
        schedule 8, it, .3, .6, .3, (istep == 7 ? 196 : 262)
      endif
      istep += 1
    od
    ibar += 1
  od
  schedule 2, 4, 1.4, .8, .5, 55     ; 808 hits in bar 3
  schedule 2, 4.875, 1.2, .7, .5, 62
endin
</CsInstruments>
<CsScore>
i 100 0 0.01
i 99 0 8.8
</CsScore>
</CsoundSynthesizer>
