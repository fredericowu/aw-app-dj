<CsoundSynthesizer>
<CsOptions>
-d -W -3 -o /dev/null
</CsOptions>
<CsInstruments>
; Csound textures: vinyl crackle (dust2) + hiss, tape wow/flutter (modulated delay), bit-crush + sample-rate hold
; (fold), rain (brown-ish noise bed + random droplets).
sr = 44100
ksmps = 32
nchnls = 2
0dbfs = 1
gaChord init 0

instr 1 ; soft chord source (sine stack), written to a global so the texture instruments process it
  a1 = 0
  a1 += oscili(.12, mtof:i(57))
  a1 += oscili(.12, mtof:i(60))
  a1 += oscili(.12, mtof:i(64))
  a1 += oscili(.1,  mtof:i(67))
  gaChord = a1 * linseg(0, .3, 1, p3 - .6, 1, .3, 0)
endin

instr 2 ; crackle + hiss over the wow/flutter chord
  ac   dust2 .4, 9                      ; ~9 random clicks per second
  ac   butterhp ac, 1200
  ah   butterhp noise(.006, 0), 4000
  kd   = 5 + 2.5 * oscili:k(1, .5) + .25 * oscili:k(1, 7)    ; delay in ms: wow (0.5 Hz) + flutter (7 Hz)
  aw   vdelay3 gaChord, kd, 20
  outs aw + ac + ah, aw + ac + ah
endin

instr 3 ; bit-crush: quantize to p4 bits, then hold every p5 samples (sample-rate reduction)
  ilev = 2 ^ (p4 - 1)
  a1   = round(gaChord * ilev) / ilev
  a1   fold a1, p5
  outs a1 * .7, a1 * .7
endin

instr 4 ; rain: low-passed brown-ish noise + high droplets, roomy
  ab   butterlp noise(.5, .95), 900       ; beta .95 = darker noise
  ad   dust2 .15, 35
  ad   butterhp ad, 2500
  aL, aR reverbsc ab + ad, ab + ad * .8, .7, 7000
  outs ab * .5 + aL * .3, ab * .5 + aR * .3
endin
</CsInstruments>
<CsScore>
i 1 0 9
i 2 0 3
i 3 3 3 6 4
i 4 6 3
</CsScore>
</CsoundSynthesizer>
