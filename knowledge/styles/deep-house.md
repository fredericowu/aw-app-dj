# Deep House
Deep house is Chicago house slowed slightly and softened: a steady four-on-the-floor kick, swung hats and shakers, a warm round bassline that sits between the kicks, and jazz-funk and soul harmony (minor 7, major 7 and 9th chords) played as soft stabs or organ-like pads. It feels late-night and restrained rather than euphoric; the groove and the chord colour do the work, not drops.

## Tempo and swing
- Typical: 118-124 BPM. Wikipedia gives 110-125 BPM overall; EDMProd's classic deep house guide gives 120-128 and builds its example at 125; Native Instruments builds its example at 124.
- Extremes: around 110-115 for very laid-back, jazzy tracks; 125-126 shades into tech house.
- Default for this station: 120 BPM (one bar = exactly 2.0 s).
- Swing: 16th-note swing on hats, shakers and percussion, roughly 54-62% in MPC terms (50% = straight, 66% = full triplet). EDMProd uses Ableton's "MPC4000 16 Swing 61" groove; treat 58-61% as a solid default (approximate).
- Keep the kick dead on the grid and swing only the tops (MusicRadar tip 1). Apply the same groove to the bass MIDI so bass and drums lock (EDMProd).

## Keys and modes
- Mostly minor keys (NI: "usually in a minor key"). Common picks: A minor, F minor, B minor, G minor, C minor.
- Dorian is very common: the natural 6th lets a minor tonic move to a major IV chord (i7 to IV7, e.g. Am7 to D7 or D9) which gives the "soulful" lift.
- Aeolian works for darker tracks; avoid harmonic-minor drama (leading-tone V chords sound too classical for the style).
- Why: minor 7 and 9 chords are ambiguous and warm, they loop for minutes without fatigue, and they leave room for a vocal-like hook.

## Drums
Legend: X = accent (velocity 110-127), x = normal (80-100), g = ghost (30-55), o = open hat, . = rest.

Pattern A, classic groove (bars 1-2 of a loop):
```
step  1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16
kick  X . . . X . . . X . . . X . . .
clap  . . . . X . . . . . . . X . . .
chat  g . x g g . x g g . x g g . . g
ohat  . . . . . . . . . . . . . . o .
shak  g x g x g x g x g x g x g x g x
rim   . . . . . . . g . . . . . . x .
```
Pattern B, fill / B-section variation (last bar of an 8-bar phrase):
```
step  1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16
kick  X . . . X . . . X . . . X . . .
clap  . . . . X . . . . . . . X . . g
chat  x . . x x . . x x . . x x . x x
ohat  . . o . . . o . . . o . . . . .
conga . . . x . . g . . x . . x . g x
tom   . . . . . . . . . . . . x . x x
```
- Velocity shape: kick constant 110-120; clap 100-115 with a softer layer 5-15 ms late (EDMProd layers two claps with a small track delay to avoid a thin clap); closed hats alternate x and g so the offbeat "tss" is louder than the 16ths around it; shaker alternates g and x so the second 16th of each pair is pushed by swing.
- Per-instrument humanize: hats and shakers +-3 to 8 ms random timing and +-8 velocity; percussion (conga, rim) a little late (5-15 ms) for a lazy feel; kick and clap on grid.
- Open hat and closed hat must choke each other (MusicRadar tip 22: mute groups).
- Fill idea from EDMProd: 909-style toms and snares in the last bar of a phrase, repeated 8 bars later with a variation. Muting the kick for one bar is itself a transition cue.

## Bass
- Waveform: sine, or saw/square low-passed until it is nearly a sine. A subtle second layer (triangle or filtered saw one octave up) adds note definition on small speakers.
- Filter: 24 dB low-pass, cutoff 200-600 Hz, resonance low (0.1-0.25); a small filter-envelope amount (+200 to +500 Hz, decay 80-150 ms) gives a soft "pluck" on each note.
- Amp envelope: attack 2-5 ms, decay 200-400 ms, sustain 60-80%, release 30-80 ms. Mono, legato, no overlapping notes (EDMProd).
- Register: roots around A1-A2 (55-110 Hz); occasional jumps to the octave above for movement.
- Rhythm: notes placed between the kicks (EDMProd), short offbeat notes plus one longer note per bar. Bass doubles as harmony and rhythm.
- Original example line (A dorian over Am9 | D9, one bar per chord; "-" = tie):
```
step  1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16
bar1  . . A2 - . . A1 . . . A2 - . C3 . G2
bar2  . . D2 - . . D2 . . . F#2 - . A2 . E2
```

## Harmony
- Vocabulary: m7, m9, m11, maj7, maj9, dominant 9 and 13, 7sus4 (9sus4). Attack Magazine: adding 7th chords is the simplest route to a deep house feel; 9ths and 11ths are commonly stacked on top.
- Voicings: close voicings in the C3-C5 range, root often omitted (bass plays it). Drop the 7th down an octave to keep shapes compact and to create a descending top line (Attack's Am7-Em7-Dm7 example gives an E-D-C top melody).
- Voice leading: move by step, keep common tones; the highest note is the most audible melody, so plan it like a melody.
- Typical progressions:
  - i7 - IV9 (dorian two-chord vamp)
  - i9 - VII maj7 - VI maj7 - v7 (descending aeolian)
  - IVmaj7 - iii7 (Attack's Fmaj7 - Em7 loop, relative to C)
  - i7 - III maj7 - v7 (Attack's analysis of an F minor classic: Fm7 - Abmaj7 - Cm7)
  - ii9 - V13sus4 - Imaj9 (jazz cadence for a brighter section)
- Concrete example in A minor (dorian), 2 bars per chord, 8-bar loop:
  Am9 (A C E G B) | D9 (D F# A C E) | Fmaj7 (F A C E) | Em7 (E G B D).
  Voicing hints: Am9 as C3 G3 B3 E4; D9 as C3 F#3 A3 E4 (only two top notes move).
- Chord rhythm: offbeat stabs (steps 3, 7, 11 or a syncopated 4-and pattern), or sustained organ/string chord with filter movement.

## Lead and hook
- Leads are sparse: an electric-piano (FM or Rhodes-like) motif, an organ riff, a soft sine/triangle pluck with dotted-eighth delay, or a dub-style chord stab with quarter-note delay (NI example).
- Hook length: 1-2 bars repeated, with a variation every 4th or 8th bar. Density: 3-6 notes per bar; leave space.
- Call and response: hook in bar 1, answer from a stab or organ in bar 2; or call on keys, response on a delayed pluck.
- Vocal chop substitutes (no samples): formant-filtered saw (two band-pass filters at vowel formants, e.g. "ah" ~ 700 Hz + 1200 Hz) played in short 1-3 note phrases; FM "ooh" with slow attack; a sine pad through a vocoder-like comb filter. Keep chops to single syllable-length notes with reverb and delay (EDMProd warns not to overdo vocal chops).

## Pads and texture
- Warm analog-style string pad (2-3 detuned saws, low-pass 1.5-4 kHz, attack 300-800 ms, release 1-2 s), sitting under the chords.
- Organ-as-strings (long organ chords) is part of the classic sound (Can You Feel It used a Juno-60 and TR-909, per Wikipedia).
- Lo-fi bed: band-limited noise or bit-reduced, high-passed, mono pad underneath (EDMProd's reversed, bit-crushed background pad).
- Vinyl-like crackle and room tone very low (-35 to -45 dB) for depth.
- Slow LFO on pad cutoff (0.05-0.2 Hz) or an auto-pan notch filter on keys at ~1.5 Hz (MusicRadar tip 4).

## FX and transitions
- Sidechain: duck all musical elements from the kick (EDMProd, MusicRadar, NI all do this). Bass 4-8 dB of gain reduction, pads/keys 2-5 dB; attack 0-5 ms, release 120-200 ms at 120 BPM so the pump recovers before the next offbeat.
- Delay: dotted-eighth or quarter-note on stabs and leads, high-passed at 200-300 Hz in the send (MusicRadar tip 10).
- Reverb: medium plate/room 1.2-2.5 s, low density on stabs (EDMProd), high-pass 250 Hz.
- Risers are subtle: filtered noise 4-8 bars long, -14 to -20 dB, or a reversed reverb tail of the next chord. No big EDM impacts.
- Filter automation: low-pass on chords opening from ~400 Hz (NI example filters its pad at 400 Hz) to 3-5 kHz across 16 bars; high-pass sweep on the drum bus in the last 2 bars before a return.
- Breakdown: keep hats and percussion, remove kick (EDMProd).

## Arrangement
Template at 120 BPM: one bar = 4 beats x 60/120 = 2.0 s.

| Section | Bars | Seconds | Content |
|---|---|---|---|
| Intro | 8 | 8 x 4 x 0.5 = 16.0 | hats, shaker, kick, filtered chords |
| Groove A | 16 | 16 x 4 x 0.5 = 32.0 | + bass, clap, chords open up |
| Main B | 16 | 32.0 | + hook/lead, organ, conga |
| Breakdown | 8 | 16.0 | no kick, pads, hook echo, rising filter |
| Build | 8 | 16.0 | kick back at half density, riser, fill bar 8 |
| Main B2 | 16 | 32.0 | everything, hook variation, extra stab |
| Outro | 16 | 32.0 | remove lead, then chords, end on drums + bass |
| Total | 88 | 88 x 4 x 0.5 = 176.0 s | |

Change something every 8 bars (EDMProd), even if it is one hat or a filter step.

## Mix notes
- Low end: kick fundamental ~45-60 Hz, bass fundamental 55-110 Hz; tune the kick to the key or pick bass roots that avoid the kick's pitch. Sidechain or envelope-duck the bass under each kick.
- High-pass everything that is not kick or bass at 100-150 Hz; cut low-mids (200-400 Hz) on pads and keys where they overlap (EDMProd).
- Stereo: mono below ~120 Hz (kick, bass, sub of pads); pan shakers, congas and hats across the field (MusicRadar tip 11); stabs moderately wide, pads widest.
- Drums need mainly gain staging; light bus glue (1-2 dB).
- Club reference loudness: commercial dance masters measure roughly -6 to -11 LUFS integrated with true peaks near 0 dBTP (iZotope analysis); deep house often sits at the quieter end (~-9 to -11 LUFS, approximate).
- Station rule: this station normalizes every track to -16 LUFS integrated with sample peak at or below -1 dBFS, so leave headroom and do not over-limit. A mix peaking around -6 dBFS with gentle bus compression will survive normalization with its transients intact.

## Common mistakes
- Everything quantized straight: no swing on hats and shakers makes it robotic (EDMProd).
- Swinging the kick too, which blurs the pulse.
- Triad-only harmony: plain major/minor triads sound like generic EDM, not deep house.
- Bass notes overlapping or clashing with the kick (no mono/legato, no ducking).
- Over-bright, over-resonant bass or a busy melodic bassline that fights the chords.
- Single thin clap with no layering or room.
- Too many vocal chops or leads; deep house needs space.
- Mud in 200-400 Hz from unfiltered pads, keys and reverb returns.
- Big EDM risers, white-noise impacts and drops; they break the mood.
- Over-limiting the master: flat transients and no pump.

## Engine notes
- Kick: sine with pitch sweep ~150 -> 50 Hz over 30-60 ms, amp decay 250-350 ms, plus a 2-3 ms click; clap: 3 bursts of band-passed noise 8-12 ms apart plus a short noise tail; hats: high-passed noise or 6 detuned square oscillators; see cookbook `drums`.
- Swing: offset every even 16th by (swing% - 50)/50 x one 16th duration (e.g. 58% at 120 BPM delays it by ~20 ms); only for hats, shaker, perc lanes; see cookbook `drums`.
- Bass: sine plus low-passed saw, 24 dB filter with short envelope, mono legato; see cookbook `bass`.
- Chords: Rhodes-like FM electric piano (modulator ratio 1:1 or 14:1 for the tine, short mod envelope) or a soft organ (additive sines at 1, 2, 3, 4 harmonics); see cookbook `keys`.
- Pads and vocal-chop substitutes: detuned saws with slow attack, formant band-pass pairs for "ah/oh"; see cookbook `textures` and `leads`.
- Pump and space: kick-keyed gain envelope (or a scheduled volume curve) on the music bus, delay/reverb sends high-passed; final gentle limiting only; see cookbook `fx` and `mix`.

## Sources
- https://en.wikipedia.org/wiki/Deep_house : BPM 110-125, Chicago origin 1985, Larry Heard, jazz-funk chords, Juno-60 and TR-909.
- https://en.wikipedia.org/wiki/Can_You_Feel_It_(Larry_Heard_song) : 1986 release, Juno-60, TR-909, long organ-like chords.
- https://www.attackmagazine.com/technique/passing-notes/passing-notes-deep-house-chords/ : maj7/min7 vocabulary, 9th/11th extensions, voicing by dropping the 7th, example progressions.
- https://www.edmprod.com/how-to-make-classic-deep-house/ : 120-128 BPM, MPC4000 swing 61 groove, layered claps, bass between kicks, mono legato, sidechain, 8-bar change rule, mistakes.
- https://www.native-instruments.com/blogs/blog/how-to-make-a-deep-house-track : 124 BPM, minor keys, drum placement, pad low-pass at 400 Hz, dotted-eighth delays, sidechain bus.
- https://musicradar.com/tuition/tech/22-deep-house-production-tips-153784 : swing tops not kick, panning percussion, hat choke groups, filter LFO on keys, HPF on sends.
- https://www.izotope.com/en/learn/dance-electronic-analysis : measured loudness of charting dance tracks (-6.2 to -11.3 LUFS integrated).
Checked: 2026-12-12
