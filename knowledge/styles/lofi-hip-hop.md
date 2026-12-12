# Lo-fi hip hop
Slow, relaxed, jazz-tinged hip hop instrumentals (also called chillhop) where deliberate imperfection is the sound: dusty swung drums, extended 7th and 9th chords on worn electric piano or guitar, and a haze of vinyl crackle, tape hiss and wobble. It sounds like itself when everything is soft, low-passed and slightly out of time, and nothing ever peaks dramatically.

## Tempo and swing
- Typical: 70-90 BPM (Splice suggests 60-90 as a starting range). References (songbpm): Tomppabeats "Monday Loop" 69, Jinsang "affection" 84, Nujabes "Feather" felt about 91 (listed 181), J Dilla "Time: The Donut of the Heart" felt about 94 (listed 187).
- Extremes: about 60 (very sleepy) to about 95 (bouncier jazz-hop). Some trackers double these values; use the felt tempo.
- Swing: heavy and loose, roughly 55-66% MPC-style 16th swing (approximate), plus off-grid drift. Native Instruments drags every second hi-hat and every second snare slightly late; Splice notes rhythms stay "off the grid".
- Default for this station: 80 BPM, 60% swing on hats.

## Keys and modes
- Major keys with major 7th colour (Bb, Eb, F, Db, Ab: piano-friendly "flat" keys) for warm, nostalgic moods.
- Minor and Dorian (raised 6) for melancholy; minor 9 and minor 11 chords sound wistful rather than dark.
- Keys mostly in mid register; bass E1-A2. Detuned or pitch-wobbled sources mean absolute tuning can drift a few cents, which is part of the charm.

## Drums
Legend: X = accent (velocity 110-127), x = normal (80-100), g = ghost (30-55), o = open hat, . = rest.

Main groove (NI: kick on 1 and 3, snare on 2 and 4, steady 8th hats, off-beat hits softer):
```
step  1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16
kick  x . . . . . . g x . . . . . . .
snare . . . . x . . . . . . . x . . .
chat  x . g . x . g . x . g . x . g .
shkr  . g . . . g . . . g . . . g . .
```
Variation (lazy pickup kick, ghost snares, rim, open hat to end the phrase):
```
step  1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16
kick  x . . . . . . . . . x . . . g .
snare . . . . x . . g . . . . x . . g
chat  x . g . x . g . x . g . x . . .
rim   . . . . . . . . . . . g . . . .
ohat  . . . . . . . . . . . . . . o .
```
- Note the dynamics: lo-fi rarely uses full accents (X). Keep kicks and snares in the 85-100 range, ghosts 35-50.
- Kick: soft, round, low-passed (around 2-4 kHz), little click; on the grid for beat 1, others drifting.
- Snare: dusty, rimshot-ish or brushed; every second snare 10-30 ms late (NI). Layer a soft clap or rim for texture.
- Hats: 8ths with alternate soft notes; every second hat late (NI) by 15-35 ms; low-passed and slightly bit-reduced.
- Percussion: shaker, rim, finger snaps, occasional bongo; hand-played feel (LANDR suggests one-shots played by hand over a loop).
- Drum bus: cut the very low and very high ends, reduce sample rate (NI used 13 kHz), short small reverb around 16% wet.

## Bass
- Waveform: sine or triangle (electric or upright substitute), soft saturation; or a round synth bass. LANDR: make the bass active and melodic, outlining chords, not only a sub 808.
- Filter: low-pass 400-800 Hz, no resonance; gentle pluck envelope.
- Envelope: A 5-10 ms, D 400 ms, S 40%, R 100 ms.
- Register: E1-A2.
- Pattern: chord roots with small fills, notes nudged off-grid (NI used a bass moved off the grid for groove), plus tape wobble on the bass bus (NI: tape delay at 0 ms, 100% wet, for saturation and wow/flutter).
- Original example in Eb major over the progression below (8th grid, one bar per chord, - = rest):
  `F1 - - F1 - C2 - Eb2 | Bb1 - - - Ab1 - F1 - | Eb1 - - Eb1 - Bb1 - D2 | C2 - - G1 - C2 Bb1 -`

## Harmony
- Vocabulary: major 7, minor 7, dominant 9 and 13, minor 9 and 11, maj9, half-diminished (m7b5), 6/9; triads alone are rare (Splice). Rootless jazz voicings in the left hand (3-7-9 or 7-3-13), melody note on top.
- Use inversions and shared tones so neighbouring chords move smoothly (Splice); 2-chord and 4-chord loops repeated throughout.
- Typical progressions:
  - ii7 - V7 - Imaj7 (jazz cadence)
  - ii7 - IVmaj7 (shared tones; Splice's Dm7 to Fmaj7 example in C)
  - Imaj7 - vi7 - ii7 - V7 (turnaround)
  - IVmaj7 - iii7 - vi7 (falling, nostalgic)
  - i9 - iv9 (two-chord minor vamp)
- Concrete example in Eb major (4 bars, ii9 - V13 - Imaj9 - VI7b9): Fm9 (F1; Ab3 C4 Eb4 G4) | Bb13 (Bb1; Ab3 D4 G4) | Ebmaj9 (Eb1; G3 Bb3 D4 F4) | C7b9 (C2; E3 Bb3 Db4).

## Lead and hook
- Sounds: felt or upright piano, FM electric piano, soft nylon/jazz-guitar pluck, muted trumpet or flute-like sine leads, vibraphone, a short saxophone-like phrase (NI adds a subtle sax).
- Hook design: a slow 2-4 bar motif, 3-6 notes per bar, built on chord tones and 9ths; a counter-melody spread across several bars (LANDR). Add the extra lead only in the final section (NI).
- Synthesized substitute for a chopped jazz/soul sample:
  - Play the 7th/9th progression on an FM EP or piano with velocity variance, render it.
  - Chop the render into 1/4 or 1/8 slices and re-trigger them in a new order, letting some slices overlap or cut off.
  - Resample down 2-4 semitones (pitch and tempo drop together, like vinyl at the wrong speed).
  - Tape wobble: pitch LFO 0.3-1 Hz at 5-20 cents (wow) plus a faster 5-8 Hz flutter at 2-5 cents (approximate values).
  - Bitcrush 10-12 bit, sample-rate 13-26 kHz (NI 13 kHz; SP-1200 era 26.04 kHz per Mastering The Mix), low-pass 3-6 kHz, high-pass 150 Hz, light saturation focused around 100 Hz-10 kHz.

## Pads and texture
- Vinyl crackle bed (random clicks and pops plus low-level filtered noise), tape hiss, room tone or field-recording ambience (rain, distant city), kept subtle so it does not mask the music (LANDR, Splice).
- Warm string or choir pad in B sections, slow attack, low-passed.
- Reverb: small to medium rooms; roll off the high end after the reverb so it does not sound bright (Mastering The Mix).

## FX and transitions
- Moving low-pass filter fading in the intro (NI) and closing at the outro.
- Drop-outs: mute the drums for 1-2 bars, leaving chords and crackle.
- Tape stop or slow-down on the final chord; brief vinyl "spin-back" style pitch dive.
- Strong sidechain pumping of chords to the kick is a stylistic choice (often heavier than in other genres).
- Keep changes gradual, no big climaxes (NI): add or remove one or two layers per section.

## Arrangement
Template at 80 BPM. One bar = 4 x 60 / 80 = 3.0 s.

| Section | Bars | Seconds (bars x 3.0) | Content |
|---|---|---|---|
| Intro | 4 | 12 | chords only, low-passed, crackle |
| A | 16 | 48 | drums and bass in, filter open |
| B | 8 | 24 | new chord pair or pad, lead motif |
| A2 | 16 | 48 | A plus counter melody, drum variation |
| Break | 4 | 12 | drums out, chords and texture |
| B2 | 8 | 24 | B plus extra lead layer (final section) |
| Outro | 4 | 12 | filter closes, tape stop |
| Total | 60 | 180 | 60 x 4 x 60 / 80 = 180 s |

## Mix notes
- Low end: soft kick around 60-80 Hz, bass fundamental 50-110 Hz; high-pass chords and textures at 120-150 Hz. Mute kick and bass to check what else lives in the lows (Mastering The Mix).
- Kick and bass: lock them rhythmically, sidechain chords (not bass) to the kick.
- Highs are deliberately dull: low-pass busses around 8-12 kHz; nothing harsh above 10 kHz except a little crackle.
- Stereo: drums and bass centre, keys moderately wide, textures wide and low.
- Typical loudness: lo-fi masters are usually gentler than other hip hop, roughly -14 to -10 LUFS integrated (approximate); streaming normalizes to about -14 LUFS (Apple about -16) with at least 1 dB true-peak headroom recommended (iZotope).
- This station normalizes every track to -16 LUFS integrated with sample peak at or below -1 dBFS, so leave headroom and do not over-limit.

## Common mistakes
- Crackle and hiss so loud they mask the music.
- Perfectly quantized, bright drums: sounds like stock pop, not lo-fi.
- Plain triads instead of 7th/9th voicings.
- Overusing wobble until the chords sound out of tune or seasick.
- Big EDM-style builds and drops; the style should stay level and calm.
- Muddy low mids from stacked chords, pads and crackle without high-passing.
- A loop that never evolves over three minutes: add and remove layers every 8-16 bars.

## Engine notes
- `drums`: soft synthesized kick and noise snare, low-passed hats; apply per-hit late offsets to every second hat and snare and random velocity drift.
- `keys`: FM electric piano or piano rendering of extended chords, then slice and resample down a few semitones for a chopped feel.
- `bass`: sine/triangle with soft saturation and a low-pass, notes slightly off-grid.
- `textures`: generated vinyl crackle (random impulses plus filtered noise), hiss, optional rain-like noise.
- `fx`: tape wow/flutter via pitch LFOs, bitcrush and sample-rate reduction, low-pass sweeps, tape stop at the end.
- `mix`: sidechain chords to the kick, dull the top end, keep generous headroom.

## Sources
- https://splice.com/blog/how-to-make-lofi-music/ : 60-90 BPM range, off-grid rhythms, 7th chords, crackle, tape hiss and wobble, reduced bitrate.
- https://splice.com/blog/lo-fi-chord-progressions/ : 7ths, 9ths, 11ths, 13ths, inversions and shared tones, Dm7 to Fmaj7.
- https://www.native-instruments.com/blogs/blog/how-to-make-lofi-music : late every-second hat and snare, 13 kHz sample rate, small reverb, tape wobble on bass, arrangement approach.
- https://blog.landr.com/how-to-make-lo-fi-hip-hop : textures, chopped jazz/soul loops, melodic bass, hand-played percussion.
- https://www.masteringthemix.com/blogs/learn/how-to-make-lo-fi-hip-hop : SP-1200 26.04 kHz, saturation band 100 Hz-10 kHz, dull reverb tails, low-end checks.
- https://en.wikipedia.org/wiki/Lo-fi_music : origins in 2000s beatmaking, SP-303/404, Nujabes, J Dilla, Madvillainy, YouTube streams.
- https://www.izotope.com/en/learn/mastering-for-streaming-platforms.html : streaming normalization and true-peak headroom.

Checked: 2026-12-12
