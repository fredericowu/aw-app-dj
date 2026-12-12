# Afro House
Afro house is South African-rooted house: a deep, round four-on-the-floor kick under interlocking hand percussion (congas, bongos, shakers, claves, rims) that carries polyrhythms such as 3-against-4 and clave figures, with sparse minor-key chords, a simple repetitive bass, and chant-like or soulful vocal phrases. It grows by adding one percussion layer at a time rather than through big drops.

## Tempo and swing
- Typical: 118-124 BPM. NI gives a 110-125 range with 118-122 often preferred and builds at 122; Futureproof gives mostly 118-125 (115 for deeper, 128 for peak-time) and targets ~120.
- Extremes: Wikipedia lists 80-122 BPM with some tracks up to 160, reflecting the broad South African family (kwaito, tribal, soulful). For this station stay in 115-126.
- Default for this station: 122 BPM (one bar = 1.967 s).
- Swing: percussion swung or given a triplet feel (Futureproof); roughly 56-64% 16th swing in MPC terms on congas, shakers and rims (approximate). Kick and clap straight. Some lanes can sit on a 12/8 triplet grid against the straight 16ths for true polyrhythm.

## Keys and modes
- Minor keys: D minor, A minor, G minor, E minor (Futureproof); NI's example is in G minor with a G minor 9 pad.
- Aeolian (natural minor) built on i, VII, VI, iv; dorian for brighter, more soulful tracks.
- Pentatonic minor works well for vocal-like hooks, marimba and kalimba riffs.
- Why: minor modes give the hypnotic, spiritual mood; few chords leave space for percussion and vocals.

## Drums
Legend: X = accent (velocity 110-127), x = normal (80-100), g = ghost (30-55), o = open hat, . = rest.

Pattern A, core groove (clave-like rim figure 3-3-4-3-3 across 16 steps, steps 1, 4, 7, 11, 14):
```
step  1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16
kick  X . . . X . . . X . . . X . . .
clap  . . . . x . . . . . . . x . . .
chat  . . x . . . x . . . x . . . x .
shak  x g g x g g x g g x g g x g g x
rim   x . . x . . x . . . x . . x . .
conga . . g . . x . g . . x . g . x .
```
Pattern B, full groove with toms/low conga and open hat:
```
step  1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16
kick  X . . . X . . . X . . . X . . .
clap  . . . . X . . . . . . . X . . .
chat  g . x g g . x g g . x g g . . g
ohat  . . . . . . . . . . . . . . o .
bongo . x . g . x g . . x . g . x g .
tom   . . . . . . . x . . . . . . x .
shak  g x g x g x g x g x g x g x g x
```
- Pattern A's shaker accents every 3 steps (x g g) against the 4-step kick: the 3-against-4 tension Futureproof describes. It resets each bar so the phrase stays aligned.
- Velocity shape: kick 110-120, round with minimal click; clap soft (80-100) and sometimes only on beat 4 or omitted in intros; conga open tones x, slaps X, muted tones g; shakers mostly ghosted with accents.
- Humanize: percussion +-5 to 12 ms, congas and bongos a little late; random velocity +-10 on all hand percussion; kick on grid.
- Build a call and response between percussion layers rather than one looped pattern (Futureproof): e.g. conga plays a 2-bar phrase, bongo answers in the gaps.
- Mix acoustic-style hits with electronic ones such as a 909-style rimshot (Futureproof).

## Bass
- Waveform: warm analog-style filtered saw or Moog-style patch (Futureproof), or a pure sub sine (NI uses a "Bump" sub bass). Optional soft triangle layer for definition.
- Filter: 24 dB low-pass, cutoff 150-500 Hz, resonance 0.1-0.25; open the filter for energy, close it to mellow (Futureproof).
- Envelope: attack 3-10 ms (round), decay 250-500 ms, sustain 50-70%, release 60-120 ms.
- Register: G1-G2 (49-98 Hz); NI's line plays G2 with moves to C3 and D3.
- Rhythm: simple, repetitive, following chord roots (Futureproof); offbeat and syncopated so it answers the kick; drop it out for a bar or two for tension.
- Original line in D minor over Dm9 (2 bars; "-" = tie):
```
step  1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16
bar1  . . D2 - . . . D2 . . F2 - . . D2 .
bar2  . . D2 - . . . A1 . . C2 - . . D2 .
```

## Harmony
- Vocabulary: minor triads, m7, m9, m11, maj7 on VI and III, sus2/sus4; extended chords as a single-chord groove (NI plays a single-chord groove in G minor using extended chords).
- Voicings: open voicings with 9th and 11th on top; keep the low root out of chords (HPF chords around 140 Hz as NI does).
- Harmonic rhythm: one chord per 1-2 bars (Futureproof), or one chord for 8-16 bars with rhythmic variation.
- Typical progressions:
  - i - VII - VI - iv (Futureproof: Am-G-F-Dm, melancholic)
  - iv - VI - i - VII (Futureproof: Dm-F-Am-G, uplifting)
  - i9 (single chord vamp)
  - i - v - VI - iv
  - i7 - IV9 (dorian lift for soulful sections)
- Concrete example in D minor, 2 bars per chord: Dm9 | C(add9) | Bbmaj7 | Gm11.
  Voicings: Dm9 = F3 A3 C4 E4; Cadd9 = E3 G3 C4 D4; Bbmaj7 = F3 A3 D4; Gm11 = F3 Bb3 C4 D4 (top voice E-D-D-D, stable).
- Played chords should keep human timing and velocity variation (NI recorded keys live; programmed alternatives with less variation also work).

## Lead and hook
- Lead sounds: marimba, kalimba-like plucks, mallets (Splice cites congas, mallets and keys as organic elements), flute-like sine with breath noise, saxophone-like lead, warm electric keys stabs.
- Hook length: 1-2 bars, repeated and varied by one or two notes every 4 bars; moderate density (4-8 notes per bar), pentatonic.
- Call and response: chant-like phrase answered by a marimba or percussion fill; mimic a lead vocal / group response structure.
- Vocal substitutes: Futureproof recommends spoken word, chants or short soulful hooks treated as atmosphere. Synthesize: formant-filtered saw "choir" chanting a 2-3 note pentatonic figure, rhythmically gated to lock with percussion; FM "ooh" pads; a low male-register formant drone. Treat with heavy reverb and delay.
- Process organic-sounding instruments with distortion and filtering so they become textures (Splice).

## Pads and texture
- Swirly airy pad in the background, plus a brighter saw pad for high-energy moments (Futureproof).
- Field-recording substitutes (no samples): filtered noise "wind", random-triggered short chirps (sine with fast pitch envelope) for birds, low rumbling noise for crowd, all at -30 to -40 dB.
- Long-reverb arps (NI uses a morphing arp very low in the mix) for movement.

## FX and transitions
- Sidechain: gentle; bass 4-6 dB, pads 2-4 dB, attack ~2 ms, release 150-220 ms at 122 BPM.
- Percussion sits further back with more reverb, kick and bass dry and upfront (Futureproof).
- Transitions by layering: add one element at a time (a percussion layer, a filter opening, a pad swell). Avoid big drops (Futureproof).
- Breakdowns: drop kick and bass; pads and one percussion element carry it (Futureproof).
- Risers: slow tom/conga rolls (8ths to 16ths over 2-4 bars), shaker crescendos, reversed reverb on a chant; filtered noise kept low.
- Filter automation on bass (opening for energy) and on percussion bus (high-pass before returns).

## Arrangement
Template at 122 BPM: one bar = 4 x 60/122 = 1.967 s; 4 bars = 7.87 s; 8 bars = 15.74 s; 16 bars = 31.48 s.

| Section | Bars | Seconds | Content |
|---|---|---|---|
| Percussion intro | 16 | 16 x 4 x 60/122 = 31.48 | kick, shaker, rim, then conga |
| Groove A | 16 | 31.48 | + bass, clap, soft chords |
| Hook A | 16 | 31.48 | + chant/lead hook, bongos, pad |
| Breakdown | 8 | 15.74 | no kick/bass, pad, one perc, chant echo |
| Build | 4 | 7.87 | conga roll, filter opening |
| Hook B | 16 | 31.48 | full groove, hook variation, marimba answer |
| Outro | 16 | 31.48 | remove hook, pads, then back to percussion |
| Total | 92 | 92 x 4 x 60/122 = 181.0 s | |

Club versions run 6-9 minutes with 32-64-bar percussion intros (Futureproof); this compressed template keeps the same logic at station length.

## Mix notes
- Low end: round, sub-heavy kick tuned to the root (Futureproof) around 45-55 Hz; bass 49-98 Hz; let the kick own the attack and the bass the sustain.
- High-pass everything except kick and sub bass (Futureproof); chords at ~140 Hz (NI).
- Stereo: mono below ~120 Hz; spread percussion widely (congas left, bongos right, shakers wide), clap and kick centred.
- Keep the mix sparse; if an element cannot be heard, remove it rather than turning it up (Futureproof). Tape/console-style saturation for warmth.
- Club reference loudness: charting dance tracks measure about -6 to -11 LUFS integrated with true peaks near 0 dBTP (iZotope); afro house often keeps more dynamics (approximate). Avoid a hyper-compressed sterile master (Futureproof).
- Station rule: this station normalizes every track to -16 LUFS integrated with sample peak at or below -1 dBFS, so leave headroom and do not over-limit. Percussion transients are the genre; protect them.

## Common mistakes
- Percussion quantized straight and at equal velocity: no groove, no call and response.
- One looped percussion pattern for the whole track instead of evolving layers.
- Overcrowding: too many percussion layers fighting in 2-6 kHz.
- Clicky, bright EDM kick instead of a round, deep one.
- Complex melodic bass lines instead of a simple groove (Futureproof).
- Big EDM drops and risers; the style builds gradually.
- Over-compressed master that flattens percussion dynamics.
- Treating "afro" as a costume: random exotic sounds and fake-language vocals; keep chants abstract (vowel formants), never imitate a specific language or artist.

## Engine notes
- Kick: sine 110 -> 48 Hz over 50 ms, minimal click, decay 300-400 ms, tuned to the key; see cookbook `drums`.
- Congas and bongos: modal synthesis (sine partials at roughly 1, 1.5, 2.0 ratios with fast pitch drop) or a short noise burst exciting a resonant band-pass at 200-450 Hz (conga) and 400-700 Hz (bongo); slaps add a noise click; see cookbook `drums`.
- Polyrhythm: generate lanes on different grids (16ths and 12/8 triplets) and humanize per lane; see cookbook `drums`.
- Bass: sine sub plus filtered saw, slow attack; see cookbook `bass`.
- Marimba/kalimba: FM or additive with fast decay (partials 1, 4, 10 for marimba); chant substitute: formant filter on a saw; see cookbook `leads` and `keys`.
- Ambience: filtered noise and synthetic chirps on a reverb send, sparse limiting at the end; see cookbook `textures`, `fx` and `mix`.

## Sources
- https://www.native-instruments.com/blogs/blog/afro-house-production-101 : 110-125 BPM (118-122 preferred), 122 BPM build, G minor extended single-chord groove, Gm9 pad HPF 142 Hz, sub bass, live-played keys.
- https://futureproofmusicschool.com/blog/afro-house-production-a-producer-s-guide-to-crafting-deep-soulful-grooves : BPM, swing/triplet percussion, 3-against-4, call and response, round tuned kick, keys and progressions, vocals as atmosphere, arrangement, mix and pitfalls.
- https://splice.com/blog/what-is-afro-house/ : South African 1990s origins, kwaito/deep/soulful roots, organic instruments, processing instruments into textures.
- https://en.wikipedia.org/wiki/Afro_house : origins, BPM range 80-122 (up to 160), artists and notable tracks.
- https://www.izotope.com/en/learn/dance-electronic-analysis : measured loudness of charting dance tracks.
Checked: 2026-12-12
