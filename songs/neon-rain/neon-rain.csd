<CsoundSynthesizer>
<CsOptions>
-d -W -3 -o /dev/null
</CsOptions>
<CsInstruments>
; "Neon Rain" - 96 BPM, A minor (Am-F-C-G), 24 bars = 60 s. All synthesis, no samples.
sr = 44100
ksmps = 32
nchnls = 2
0dbfs = 1
seed 20261208

gaDL init 0
gaDR init 0
gaRL init 0
gaRR init 0
gaDel init 0
gkduck init 1

giSine ftgen 1, 0, 16384, 10, 1

; ---------- KICK ----------
instr 1
  iamp = p4
  kf expseg 230, 0.012, 120, 0.07, 55, p3-0.082, 41
  aenv expseg 1, 0.12, 0.55, p3-0.12, 0.001
  a1 oscili aenv, kf, giSine
  aclk noise 1, 0
  aclk butterhp aclk, 2500
  aclk = aclk * expon(1, 0.01, 0.001) * 0.25
  a1 = tanh((a1 + aclk) * 1.6) * iamp * 0.9
  kd expseg 0.35, 0.22, 1, 0.01, 1
  gkduck = kd
  gaDL += a1
  gaDR += a1
endin

; ---------- SNARE (+clap layer) ----------
instr 2
  iamp = p4
  ipan = p5
  an noise 1, 0
  ab butterbp an, 2100, 1400
  ah butterhp an, 4500
  aenv expseg 1, p3, 0.001
  asntone oscili 0.5, expseg(260, 0.04, 175, p3, 150), giSine
  asnenv expseg 1, 0.11, 0.001, p3-0.11, 0.001
  a1 = (ab*0.9 + ah*0.5) * aenv + asntone * asnenv
  ; clap layer: three quick bursts
  kc = 1
  acl = an * (linseg(0,0.001,1,0.012,0,0.004,1,0.012,0,0.004,1,0.09,0))
  acl butterbp acl, 1500, 900
  a1 = tanh((a1 + acl*0.9) * 1.4) * iamp * 0.8
  aL, aR pan2 a1, ipan
  gaDL += aL
  gaDR += aR
  gaRL += aL * 0.35
  gaRR += aR * 0.35
endin

; ---------- HATS (p5=pan, p6=open) ----------
instr 3
  iamp = p4
  ipan = p5
  iopen = p6
  an noise 1, 0
  ah butterhp an, 7200
  ah butterbp ah, 9500, 5000
  aenv expseg 1, p3, 0.002
  a1 = ah * aenv * iamp * 1.3
  aL, aR pan2 a1, ipan
  gaDL += aL
  gaDR += aR
  gaRL += aL * (0.15 + 0.2*iopen)
  gaRR += aR * (0.15 + 0.2*iopen)
endin

; ---------- BASS ----------
instr 5
  iamp = p4
  icps = cpsmidinn(p5)
  kenv madsr 0.004, 0.12, 0.7, 0.08
  kfc expseg 900, 0.15, 220, p3, 180
  asaw vco2 0.5, icps, 0
  asub oscili 0.8, icps, giSine
  alp butterlp asaw, kfc
  a1 = (alp + asub) * kenv
  a1 = tanh(a1 * 1.8) * iamp * 0.7 * gkduck
  gaDL += a1
  gaDR += a1
endin

; ---------- PAD ----------
instr 6
  iamp = p4
  icps = cpsmidinn(p5)
  kenv madsr 0.9, 0.4, 0.8, 1.4
  klfo lfo 400, 0.11, 0
  a1 vco2 0.3, icps*1.004, 0
  a2 vco2 0.3, icps*0.996, 0
  a3 vco2 0.2, icps*2.0, 0
  amix = a1 + a2 + a3
  aL butterlp amix, 1500 + klfo
  aR butterlp amix * 0.98, 1350 - klfo*0.5
  aL = aL * kenv * iamp * gkduck
  aR = aR * kenv * iamp * gkduck
  gaDL += aL
  gaDR += aR
  gaRL += aL * 0.4
  gaRR += aR * 0.4
endin

; ---------- ARP PLUCK ----------
instr 7
  iamp = p4
  icps = cpsmidinn(p5)
  ipan = p6
  a1 vco2 0.5, icps, 2, 0.35
  a2 vco2 0.4, icps*1.005, 0
  kfc expseg 5500, 0.12, 900, p3, 700
  asig = butterlp(a1 + a2, kfc)
  aenv expseg 1, p3, 0.001
  asig = asig * aenv * iamp * gkduck
  aL, aR pan2 asig, ipan
  gaDL += aL
  gaDR += aR
  gaRL += aL * 0.3
  gaRR += aR * 0.3
  gaDel += (aL + aR) * 0.35
endin

; ---------- HOOK LEAD ----------
instr 8
  iamp = p4
  icps = cpsmidinn(p5)
  kenv madsr 0.02, 0.1, 0.65, 0.25
  kvib linseg 0, 0.25, 0, 0.3, 1
  kv lfo 0.006 * kvib, 5.2
  a1 vco2 0.4, icps*(1+kv)*1.003, 0
  a2 vco2 0.4, icps*(1+kv)*0.997, 0
  a3 oscili 0.3, icps*(1+kv), giSine
  kfc linseg 1200, 0.05, 4200, p3, 2200
  asig = moogladder(a1 + a2 + a3, kfc, 0.25)
  asig = asig * kenv * iamp
  aL, aR pan2 asig, 0.42
  gaDL += aL
  gaDR += aR
  gaRL += aL * 0.45
  gaRR += aR * 0.45
  gaDel += asig * 0.6
endin

; ---------- RISER / CRASH ----------
instr 9
  an noise 1, 0
  kfc expseg 400, p3, 11000
  asig = butterbp(an, kfc, kfc*0.6)
  kamp expseg 0.02, p3, 1
  asig = asig * kamp * p4
  aL, aR pan2 asig, 0.5
  gaDL += aL
  gaDR += aR
  gaRL += aL * 0.4
  gaRR += aR * 0.4
endin

instr 11
  an noise 1, 0
  asig = butterhp(an, 5500) * expseg(1, p3, 0.001) * p4
  aL, aR pan2 asig, 0.5
  gaDL += aL
  gaDR += aR
  gaRL += aL * 0.6
  gaRR += aR * 0.6
endin

; ---------- SEQUENCER (builds the whole arrangement at init time) ----------
instr 10
  ibeat = 60/96
  ibar_d = ibeat*4
  istp = ibar_d/16
  iswing = 0.16                      ; fraction of a 16th that odd steps are late
  iKv[] fillarray 1,0,0,0, 0,0,0,0.55, 0,0,0.9,0, 0,0,0,0
  iSn[] fillarray 0,0,0,0, 1,0,0,0.0, 0,0,0,0, 1,0,0,0
  iHv[] fillarray 0.9,0.35,0.6,0.35, 0.8,0.4,0.6,0.4, 0.85,0.35,0.6,0.35, 0.8,0.4,0.65,0.45
  iBassSt[] fillarray 0,3,6,10,12
  iBassLn[] fillarray 2.5,2.5,3.5,1.8,3.5
  iCh[] fillarray 57,60,64,69,  53,57,60,65,  60,64,67,72,  55,59,62,67
  iRoot[] fillarray 33,29,36,31
  iArpPat[] fillarray 0,1,2,3, 2,1,2,3, 0,1,2,3, 2,3,1,2
  ; hook: step, semitones-from-A4, length(steps) ; 2 bars
  iHkS[] fillarray 0,4,6,10,12,  0,4,6,10,12
  iHkN[] fillarray 76,79,81,79,76,  74,76,79,76,72
  iHkL[] fillarray 3,2,3,2,4,  3,2,3,2,4
  ibar = 0
  while ibar < 24 do
    ib4 = ibar % 4
    isec = (ibar < 4 ? 0 : (ibar < 12 ? 1 : (ibar < 16 ? 2 : (ibar < 22 ? 3 : 4))))
    ibt = ibar * ibar_d
    ; ---- pad: every bar until outro tail ----
    ipadamp = (isec == 0 ? 0.30 : (isec == 4 ? 0.35 : 0.24))
    ik = 0
    while ik < 3 do
      schedule 6, ibt, ibar_d*1.15, ipadamp, iCh[ib4*4+ik] - (isec==4 ? 0 : 12) + 12
      ik += 1
    od
    ; ---- build riser ----
    if (ibar == 12) then
      schedule 9, ibt, ibar_d*4, 0.35
    endif
    if (ibar == 16) then
      schedule 11, ibt, 3.5, 0.55
    endif
    istep = 0
    while istep < 16 do
      isw = ((istep % 2) == 1 ? iswing*istp : 0)
      it = ibt + istep*istp + isw
      ih = rnd(0.008) - 0.004          ; humanise
      ivr = 0.88 + rnd(0.12)
      ; ---- kick ----
      ikick = iKv[istep]
      if (isec == 0) then
        ikick = (ibar >= 2 && istep == 0 ? 0.85 : 0)
      elseif (isec == 4) then
        ikick = (istep == 0 || (istep == 10 && ibar == 22) ? 0.9 : 0)
      elseif (isec == 2) then
        ikick = (ibar >= 14 ? (istep == 0 && ibar == 14 ? 0.9 : 0) : (ikick))
      else
        ikick = (ibar % 4 == 3 && istep == 14 ? 0.8 : ikick)
        ikick = (isec == 3 && ibar % 2 == 1 && istep == 6 ? 0.7 : ikick)
      endif
      if (ikick > 0) then
        schedule 1, it+ih*0.5, 0.6, ikick*ivr
      endif
      ; ---- snare / clap ----
      isn = iSn[istep]
      if (isec == 1 || isec == 3) then
        isn = (isn == 0 && istep == 7 && ibar % 2 == 1 ? 0.22 : isn)
        isn = (isn == 0 && istep == 15 && ibar % 4 == 3 ? 0.28 : isn)
      endif
      if (isec == 4 || isec == 0) then
        isn = 0
      endif
      if (isn > 0 && isec != 2) then
        schedule 2, it+ih, 0.35, isn*ivr, 0.5 + rnd(0.1) - 0.05
      endif
      ; ---- build: accelerating snare roll ----
      if (isec == 2) then
        iroll = 0
        iprog = (ibar - 12)*16 + istep       ; 0..63
        if (ibar == 12 && (istep % 8) == 4) then
          iroll = 0.5
        endif
        if (ibar == 13 && (istep % 4) == 0) then
          iroll = 0.5 + istep*0.012
        endif
        if (ibar == 14 && (istep % 2) == 0) then
          iroll = 0.55 + istep*0.02
        endif
        if (ibar == 15 && istep < 14) then
          iroll = 0.6 + istep*0.03
        endif
        if (iroll > 0) then
          schedule 2, it, 0.3, iroll, 0.5
        endif
        if (ibar == 15 && istep >= 8 && (istep % 1) == 0) then
          schedule 2, it + istp*0.5, 0.2, 0.4 + (istep-8)*0.05, 0.45
        endif
      endif
      ; ---- hats ----
      ihv = iHv[istep] * ivr
      ihon = 1
      ihop = 0
      if (isec == 0) then
        ihon = (ibar >= 2 && (istep % 2) == 0 ? 1 : 0)
        ihv = ihv * 0.5
      endif
      if (isec == 4) then
        ihon = ((istep % 4) == 2 ? 1 : 0)
        ihv = ihv * 0.6
      endif
      if (isec == 2) then
        ihv = ihv * (0.6 + 0.4*((ibar-12)*16+istep)/64)
      endif
      if (istep == 14 && ibar % 2 == 1 && (isec == 1 || isec == 3)) then
        ihop = 1
      endif
      if (ihon == 1 && ihop == 0) then
        schedule 3, it+ih, 0.06, ihv*0.34, 0.25 + 0.5*(istep%3)/2, 0
      endif
      if (ihop == 1) then
        schedule 3, it, 0.28, 0.3, 0.7, 1
      endif
      ; ---- bass ----
      if (isec == 1 || isec == 3) then
        ibi = 0
        while ibi < 5 do
          if (iBassSt[ibi] == istep) then
            inote = iRoot[ib4] + ((ibi == 3 && ibar % 2 == 1) ? 12 : 0)
            schedule 5, it, iBassLn[ibi]*istp, 0.9*ivr, inote
          endif
          ibi += 1
        od
      endif
      if (isec == 2 && ibar < 14 && (istep % 4) == 0) then
        schedule 5, it, istp*3.5, 0.8, iRoot[ib4]
      endif
      if (isec == 4 && istep == 0) then
        schedule 5, it, ibar_d*0.9, 0.8, iRoot[ib4]
      endif
      ; ---- arp ----
      iarp = 0
      if (isec == 0 && ibar >= 1) then
        iarp = ((istep % 2) == 0 ? 0.12 + 0.03*ibar : 0)
      elseif (isec == 1) then
        iarp = 0.22
      elseif (isec == 2) then
        iarp = 0.2 + 0.1*(ibar-12)/3
      elseif (isec == 3) then
        iarp = 0.26
      endif
      if (iarp > 0) then
        inote = iCh[ib4*4 + iArpPat[istep]] + (isec >= 2 ? 12 : 0)
        ipn = 0.5 + 0.35*sin(istep*0.9 + ibar)
        schedule 7, it, istp*1.4, iarp*(0.75 + 0.25*iHv[istep])*ivr, inote, ipn
      endif
      istep += 1
    od
    ; ---- hook: bars 8-11 (answer) and 16-21 (drop) ----
    ihook = ((ibar >= 8 && ibar < 12) || (ibar >= 16 && ibar < 22)) ? 1 : 0
    if (ihook == 1) then
      ihp = ibar % 2
      ihi = 0
      while ihi < 5 do
        ix = ihp*5 + ihi
        ist = iHkS[ix]
        isw2 = ((ist % 2) == 1 ? iswing*istp : 0)
        ioct = (ibar >= 16 && ibar % 4 >= 2 ? 12 : 0)
        schedule 8, ibt + ist*istp + isw2, iHkL[ix]*istp, 0.34*(0.9+rnd(0.1)), iHkN[ix] + ioct
        ihi += 1
      od
    endif
    ibar += 1
  od
  turnoff
endin

; ---------- MASTER: reverb, ping-pong delay, glue, soft limiter, fade ----------
instr 99
  ; delay (dotted-8th ping-pong, filtered feedback)
  idt = (60/96) * 0.75
  abuf delayr 2
  atapL deltap idt
  atapR deltap idt*2
  delayw gaDel + butterlp(atapL, 3200) * 0.45 + atapR * 0.2
  aDL = atapL * 0.5
  aDR = atapR * 0.5
  ; reverb
  arL, arR reverbsc gaRL, gaRR, 0.86, 9500
  aL = gaDL + aDL + arL * 0.5
  aR = gaDR + aDR + arR * 0.5
  ; gentle bus glue + master fade
  kfade linseg 1, 56.5, 1, 4.5, 0
  aL dcblock2 aL
  aR dcblock2 aR
  aL = tanh(aL * 1.15 * kfade) / tanh(1.15) * 0.85
  aR = tanh(aR * 1.15 * kfade) / tanh(1.15) * 0.85
  outs aL, aR
  gaDL = 0
  gaDR = 0
  gaRL = 0
  gaRR = 0
  gaDel = 0
endin
</CsInstruments>
<CsScore>
i10 0 0.1
i99 0 61.5
e
</CsScore>
</CsoundSynthesizer>
