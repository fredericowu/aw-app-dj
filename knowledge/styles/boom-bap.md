# Boom bap
East Coast hip hop production style of the late 1980s and 1990s "golden age": a hard, dusty kick ("boom") and a snappy cracking snare ("bap") on a swung, head-nodding mid-tempo loop, under a chopped jazz or soul sample. It sounds like itself when the drums are loud, slightly crunchy and behind the beat, and the music loop is short and hypnotic.

## Tempo and swing
- Typical: 85-98 BPM. Reference points (songbpm): Nas "N.Y. State of Mind" 84, Mobb Deep "Shook Ones Pt. II" 94, Gang Starr "Mass Appeal" 96, A Tribe Called Quest "Electric Relaxation" 98; Native Instruments' tutorial uses 93 and MusicRadar's Dilla-style beat 95.
- Extremes: about 80 BPM (slow, heavy) to about 100 BPM. Some trackers report these songs at double time (180-190); the felt tempo is the 85-98 value.
- Swing: MPC-style 16th swing, roughly 54-66%. Attack Magazine used an MPC 3000 8ths swing template at 57% on kick and snare and a heavier 16ths template at 74% on hats, so different parts get different swing.
- Default for this station: 90 BPM, 16th swing 58% on hats, 55% on kick.

## Keys and modes
- Minor keys dominate (F# minor, Bb minor, C minor, E minor) because the sampled sources were often minor jazz/soul passages and the mood is gritty. Dorian is common (raised 6 gives a jazzy, less tragic minor).
- Major-key loops with major 7ths and 9ths for the lighter "jazz rap" strand (A Tribe Called Quest style).
- Pitched-down source material: samples were often transposed down (Attack lowered one 5 semitones), so keys are wherever the loop landed; pick any key, but keep the bass in E1-E2.

## Drums
Legend: X = accent (velocity 110-127), x = normal (80-100), g = ghost (30-55), o = open hat, . = rest.

Basic two-step boom bap (1 bar of 16ths; Native Instruments: kicks on the 1st, 4th and 6th 8th notes, snare on 2 and 4, 8th-note hats):
```
step  1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16
kick  X . . . . . x . . . X . . . . .
snare . . . . X . . . . . . . X . . .
chat  x . x . x . x . x . x . x . x .
shkr  . g . g . g . g . g . g . g . g
```
Variation bar 2 (pickup kicks, ghost snare, open hat at the end):
```
step  1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16
kick  X . . g . . x . . X X . . . . g
snare . . . . X . . g . . . . X . . g
chat  x . x . x . x . x . x . x . x .
ohat  . . . . . . . . . . . . . . o .
rim   . . . . . . . . . . . g . . . .
```
- Kick: hard acoustic-style kick, layered (MusicRadar/Attack: boost near 60 Hz, big cut near 150 Hz). Accents on beat 1; pickup kicks 15-25 velocity points lower (NI uses 100 for main hits, 85 for extra kicks).
- Snare: crisp, loud, often layered with a clap. Push the clap a few ms late of the grid for a laid-back feel (Attack), or a clap slightly ahead of the snare to widen the transient (MusicRadar's Dilla beat). Snare 0-15 ms late.
- Hats: 8ths or 16ths, swung harder than the kick, 10-25 ms late on off-beats, velocity alternating loud/soft (for example 95/70). Light auto-pan.
- Percussion: shaker or tambourine ghosts, rimshot ghost notes, an occasional cowbell or open hat at a phrase end (Attack places a cowbell on beat 1 of bar 2 and an open hat on beat 4 of bar 2).
- Humanize: randomize velocity plus or minus 8, timing plus or minus 5 ms on hats only; keep beat-1 kick on the grid.
- Grit: bit-reduce the drum bus (NI: 12-bit, about 6 kHz sample rate on the bitcrusher) for SP-1200/MPC character, then compress with a slow attack so transients breathe.

## Bass
- Waveform: sine or rounded triangle (an upright or electric bass substitute), lightly saturated so it is audible on small speakers. Attack used a simple sine-like FM bass.
- Filter: low-pass around 600-900 Hz, low resonance; a soft pluck envelope (filter decay 200 ms).
- Envelope: A 5 ms, D 300 ms, S 50%, R 80 ms; slight portamento only on slides.
- Register: E1-E2 (41-82 Hz root area), fills up to A2.
- Pattern: follows the kick, playing root, 7th and 5th for a jazzy line (NI). Original example in F minor (8th-note grid, one bar, - = rest):
  `F1 - - Ab1 - F1 Eb2 - | C2 - - - Bb1 - Ab1 -`
  The bass lands with the kick on beats 1 and the "and" of 2, then walks down on beat 4.
- Bitcrush and compress the bass with the drums for cohesion; sidechain the music loop (not the bass) to the kick.

## Harmony
- Vocabulary: minor 7, minor 9, minor 11, dominant 7 and 9, major 7 and major 9, 13 chords; jazz voicings with root in the bass and the 3rd, 7th, 9th in the right hand (rootless voicings in the C3-C5 range).
- Loops are short: 1, 2 or 4 bars, often one or two chords repeating.
- Typical progressions:
  - i7 - iv7 (two-chord minor loop)
  - ii7 - V7 - Imaj7 (jazz cadence, often as a 2-bar loop)
  - i9 - bVImaj7 - v7 (moody minor)
  - Imaj7 - vi7 - ii7 - V7 (jazz-rap turnaround)
  - i - bVII - bVI - V7 (descending minor, dramatic)
- Concrete example in F minor (2-bar loop, 2 beats per chord, i9 - iv9 - bVImaj7 - V7b9): Fm9 (F1 bass; Ab3 C4 Eb4 G4) | Bbm9 (Bb1; Ab3 Db4 F4 C5) | Dbmaj7 (Db2; F3 Ab3 C4) | C7b9 (C2; E3 Bb3 Db4).

## Lead and hook
- The "hook" is usually the sample loop itself plus a scratch or a horn stab, not a sung melody. Keep any lead sparse: a 2-4 note motif per bar.
- Synthesized substitute for a chopped soul/jazz sample:
  - Play the chord loop on an electric piano (FM tine EP) or felt piano, with occasional string pad.
  - Render it, then slice it into 1/8 or 1/4 chops and re-sequence the slices out of order, like an MPC chop.
  - Pitch it down 2-5 semitones with resampling (not time-stretch) so it gets darker and slower.
  - Bitcrush (12-bit, 22-26 kHz; the SP-1200 sampled at 26.04 kHz per Mastering The Mix), low-pass at 5-8 kHz, high-pass at 120-200 Hz, add tape wobble (slow pitch LFO 0.5-1 Hz, depth 5-15 cents) and light saturation.
  - Add a stab: short horn-like saw brass or a vibraphone hit on the 4 of bar 2.
- Melody density: low. The groove is the star.

## Pads and texture
- Vinyl crackle and soft hiss bed (very low, around -35 dB relative to drums).
- Room tone: a small dark room reverb on snare (Attack used a modest hall send on the clap).
- Occasional sustained string chord or Rhodes swell in hooks; high-passed.

## FX and transitions
- Drop-outs: cut the kick (or all drums) for the last 1-2 beats before a hook, let the loop ring.
- Filter: low-pass the sample loop in intros (kick muted for the intro, as in NI's arrangement), open it when the verse starts.
- Scratch-like FX: fast pitch-bent noise or a short vocal-like formant chirp on the 4.
- Reverse cymbal swell sparingly; tape stop on the final bar.
- Sidechain: duck the sample loop 2-4 dB under the kick.

## Arrangement
Template at 90 BPM. One bar = 4 x 60 / 90 = 2.667 s.

| Section | Bars | Seconds (bars x 2.667) | Content |
|---|---|---|---|
| Intro | 4 | 10.7 | filtered loop, hats only, no kick |
| Verse A | 16 | 42.7 | full beat, bass enters, loop open |
| Hook 1 | 8 | 21.3 | extra stab or string layer, horn motif |
| Verse B | 16 | 42.7 | variation chops, drop the loop every 4th bar |
| Hook 2 | 8 | 21.3 | hook plus extra percussion |
| Bridge | 8 | 21.3 | drums only or bass plus loop, new chord pair |
| Hook 3 and outro | 8 | 21.3 | hook, last 2 bars tape stop |
| Total | 68 | 181.3 | 68 x 4 x 60 / 90 = 181.3 s |

## Mix notes
- Drums are loud: kick and snare sit on top, louder than the music loop (NI set drums around -6.5 dB and keys around -14 dB as relative levels).
- Low end: kick around 50-70 Hz punch, bass fundamental around 60-100 Hz; cut the kick around 150 Hz, high-pass the music loop at 120-200 Hz so it never fights the bass.
- Kick and bass play together rhythmically, but the kick transient must win; light sidechain or a kick-triggered EQ dip on the bass if needed.
- Stereo: mostly mono-ish and centred; drums and bass centre, hats slightly panned, sample loop modestly wide.
- Typical loudness: commercial hip hop masters often land around -9 to -7 LUFS integrated (approximate); streaming platforms normalize to about -14 LUFS (Apple about -16) and recommend at least 1 dB true-peak headroom (iZotope).
- This station normalizes every track to -16 LUFS integrated with sample peak at or below -1 dBFS, so leave headroom and do not over-limit.

## Common mistakes
- Perfectly quantized, straight drums: no head nod.
- Same swing on every part; vary it per instrument (heavier on hats).
- Kick that is all sub, no knock: boom bap kicks need mid punch (100-200 Hz attack plus click).
- A music loop that is too clean and wide; it should sound sampled, filtered and a little crunchy.
- Too many melodic layers competing with the (absent) vocal space; leave the mids open.
- Trap-style hats rolls or 808 glides: wrong genre.
- Loop never changes: add chop variations, drop-outs and bass fills every 4-8 bars.

## Engine notes
- `drums`: synthesize a layered kick (sine body plus a short noise click), a noise-plus-tone snare with a clap layer offset by a few ms, filtered-noise hats; apply per-instrument swing offsets in code (hats later than kick).
- `bass`: sine or triangle with soft saturation and a low-pass pluck envelope; sequence root-7-5 lines that lock to kick hits.
- `keys`: FM electric piano or soft piano rendering of 7th/9th chords, then slice and re-sequence the rendered buffer to fake MPC chops.
- `textures`: vinyl crackle (sparse random clicks plus filtered noise) and hiss bed.
- `fx`: bitcrush and sample-rate reduction on drum and loop buses, tape wobble via slow pitch LFO, tape stop at the end.
- `mix`: duck the loop under the kick, high-pass the loop, slow-attack bus compression on drums.

## Sources
- https://www.attackmagazine.com/technique/beat-dissected/90s-boom-bap-hip-hop/ : MPC 3000 swing 57 (kick/snare) and 74 (hats), late clap, kick EQ, sample pitched down, sidechain.
- https://www.native-instruments.com/blogs/blog/what-is-boom-bap : history, 93 BPM example, kick/snare/hat grid, velocities 100/85, 12-bit bitcrush, root-7-5 bass, arrangement.
- https://en.wikipedia.org/wiki/Boom_bap : origin, name, drum character, producers and key releases.
- https://www.musicradar.com/tuition/tech/how-to-program-a-head-nodding-j-dilla-style-hip-hop-beat-644491 : 95 BPM, live-played swung groove, clap just ahead of snare.
- https://www.masteringthemix.com/blogs/learn/how-to-make-lo-fi-hip-hop : SP-1200 26.04 kHz sampling character.
- https://songbpm.com/@nas/ny-state-of-mind : 84 BPM reference (plus other songbpm pages in references).
- https://www.izotope.com/en/learn/mastering-for-streaming-platforms.html : streaming normalization and true-peak headroom.

Checked: 2026-12-12
