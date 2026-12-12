<CsoundSynthesizer>
<CsOptions>
-d -W -3 -o /dev/null
</CsOptions>
<CsInstruments>
; Csound basses: sub sine, rolling saw bass (vco2 + moogladder with a per-note filter envelope), 808 with portamento,
; reese (two detuned saws). p4 = MIDI note, p5 = amp.
sr = 44100
ksmps = 32
nchnls = 2
0dbfs = 1
giMix = 0.5     ; one mix gain on every output: integer PCM output clips at full scale, keep peaks below it

instr 1 ; sub: pure sine, soft attack/release to avoid clicks
  a1 oscili linsegr(0, .01, 1, .1, 0) * p5, mtof:i(p4)
  outs (a1) * giMix, (a1) * giMix
endin

instr 2 ; rolling bass: saw, 24 dB ladder low-pass, envelope opens 300 -> 1500 Hz and closes in 120 ms
  a1  vco2 1, mtof:i(p4)
  kc  expseg 1500, .12, 300, p3, 280
  a1  moogladder a1, kc, .35
  a1  = a1 * linsegr(0, .003, 1, p3, .6, .03, 0) * p5
  outs (a1) * giMix, (a1) * giMix
endin

gkGlide init 0
instr 3 ; 808 with slide: one long instance per phrase; pitch follows gkGlide through portk; p4 = first note
  kn  portk gkGlide, .06, p4           ; 60 ms glide between notes, starting on p4 (not a sweep up from 0)
  a1  oscili 1, mtof(kn)
  a1  = tanh(a1 * 2.5) * .6 * p5 * linsegr(0, .005, 1, .1, 0)
  outs (a1) * giMix, (a1) * giMix
endin
instr 4 ; sets the 808 pitch: p4 = MIDI (a p3 = 0 event runs only the init pass, so set it at init time)
  gkGlide init p4
endin

instr 5 ; reese: two saws 0.3 Hz apart (slow phasing) + sub, low-passed
  a1  vco2 .5, mtof:i(p4)
  a2  vco2 .5, mtof:i(p4) + .35
  as  oscili .6, mtof:i(p4)
  a1  moogladder a1 + a2, 600, .2
  a1  = (a1 + as) * linsegr(0, .05, 1, .3, 0) * p5
  outs (a1) * giMix, (a1) * giMix
endin
</CsInstruments>
<CsScore>
; sub (bars 1-2 at 120 BPM: a bar is 2 s)
i 1 0 2 33 .8
i 1 2 2 29 .8
; rolling bass, off-beat 16ths (bar 3)
i 2 4.125 .1 33 .6
i 2 4.25  .1 33 .6
i 2 4.375 .1 45 .6
i 2 4.625 .1 33 .6
i 2 4.75  .1 33 .6
i 2 4.875 .1 33 .6
i 2 5.125 .1 29 .6
i 2 5.25  .1 29 .6
i 2 5.375 .1 41 .6
i 2 5.625 .1 29 .6
i 2 5.75  .1 29 .6
i 2 5.875 .1 31 .6
; 808 phrase with slides (bar 4)
i 4 6 0 33
i 3 6 2 33 .8
i 4 6.75 0 36
i 4 7.25 0 28
; reese (bar 5)
i 5 8 2 33 .7
</CsScore>
</CsoundSynthesizer>
