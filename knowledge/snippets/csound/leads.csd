<CsoundSynthesizer>
<CsOptions>
-d -W -3 -o /dev/null
</CsOptions>
<CsInstruments>
; Csound leads: formant / talk-box (saw into three resonant band-passes moving between vowels) and a portamento
; sine-square lead with delayed vibrato (G-funk whistle style). Pitch is a global set by instr 9, so notes glide.
sr = 44100
ksmps = 32
nchnls = 2
0dbfs = 1
gkNote init 57
gkVow  init 0      ; 0 = a, 1 = e, 2 = i, 3 = o, 4 = u

instr 9 ; set pitch (p4 MIDI) and vowel (p5); p3 = 0 events run only the init pass, so assign at init time
  gkNote init p4
  gkVow  init p5
endin

instr 1 ; talk-box: one long instance; formant centres interpolate between vowels (table lookups); p5 = first note
  kn   portk gkNote, .03, p5
  a1   vco2 1, mtof(kn)
  kv   portk gkVow, .05
  kf1  tablei kv, 1
  kf2  tablei kv, 2
  kf3  tablei kv, 3
  af   = butterbp(a1, kf1, kf1 * .2) + butterbp(a1, kf2, kf2 * .15) * .6 + butterbp(a1, kf3, kf3 * .1) * .3
  af   = af * 2.5 * linsegr(0, .02, 1, .2, 0) * p4
  outs af, af
endin

instr 2 ; whistle lead: 120 ms glide, vibrato fades in over 0.4 s; p5 = first note
  kn   portk gkNote, .12, p5
  kvib = oscili:k(.25, 5.5) * linseg(0, .4, 1)
  a1   oscili 1, mtof(kn + kvib)
  a2   vco2 .12, mtof(kn + kvib), 2, .5
  a1   = (a1 + a2) * linsegr(0, .05, 1, .3, 0) * p4
  aD   vdelay3 a1, 375, 1000                     ; dotted-8th echo at 120 BPM
  outs a1 + aD * .3, a1 * .9 + aD * .35
endin
</CsInstruments>
<CsScore>
f 1 0 8 -2 730 530 270 570 300 300 300 300     ; F1 per vowel a e i o u (approx. Hz)
f 2 0 8 -2 1090 1840 2290 840 870 870 870 870  ; F2
f 3 0 8 -2 2440 2480 3010 2410 2240 2240 2240 2240
i 1 0 4 .5 45
i 9 0    0 45 0
i 9 .5   0 48 1
i 9 .75  0 52 3
i 9 1.5  0 50 2
i 9 2    0 45 0
i 9 2.5  0 43 4
i 9 3    0 45 0
i 2 4 4 .4 76
i 9 4    0 76 0
i 9 4.75 0 74 0
i 9 5    0 72 0
i 9 6    0 69 0
i 9 6.5  0 72 0
i 9 7    0 74 0
</CsScore>
</CsoundSynthesizer>
