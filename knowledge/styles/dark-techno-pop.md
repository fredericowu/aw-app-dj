# Dark techno-pop
Minor-key synth-pop songwriting (cold, melancholic hooks, sequenced analog bass, gated drum-machine snares) built on a steady four-on-the-floor techno pulse. It sounds like itself when a hypnotic 16th-note bass sequence and a straight machine kick drive a sad, simple synth melody inside dark, roomy reverbs.

## Tempo and swing
- Typical: 115-130 BPM (approximate). Darkwave runs slower than new wave in general (Wikipedia: "relatively slower tempos, lower pitches, and more minor keys"). Reference points: New Order "Blue Monday" about 130 BPM, Boy Harsher "Pain" about 128 BPM, The Soft Moon "Black" about 103 BPM (songbpm).
- Extremes: about 100 BPM (slow coldwave / synth-pop ballad feel) up to about 135 BPM (EBM / club techno crossover).
- Swing: straight. Machine feel is the point. At most 50-54% swing on 16th hats or percussion for a little life; kick and bass stay on the grid.
- Default for this station: 124 BPM.

## Keys and modes
- Natural minor (Aeolian) is the default: A minor, D minor, E minor, F minor, G minor. Minor keys carry the "gloomy and melancholy" character the genre is named for.
- Phrygian (flat 2) for menace: a b2 neighbour in the bass sequence (E to F) instantly darkens it.
- Dorian (raised 6) for bittersweet, more "pop" hooks.
- Harmonic minor raised 7 only in leads, sparingly, for a gothic cadence (V major to i).
- Keep the bass root on a low tonic pedal for long stretches; change chords above it.

## Drums
Legend: X = accent (velocity 110-127), x = normal (80-100), g = ghost (30-55), o = open hat, . = rest.

Main groove (1 bar, 16ths at 124 BPM):
```
step  1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16
kick  X . . . X . . . X . . . X . . .
snare . . . . X . . . . . . . X . . .
clap  . . . . x . . . . . . . x . . .
chat  g . x . g . x . g . x . g . x .
ohat  . . o . . . o . . . o . . . o .
tamb  . . . x . . . x . . . x . . . x
```
Verse variant (lighter, sparse perc, "Blue Monday" style 16th kick only as a fill):
```
step  1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16
kick  X . . . X . . . X . . . X . . .
snare . . . . X . . . . . . . X . . g
chat  x x x x x x x x x x x x x x x x
tom   . . . . . . . . . . . . . x . x
rim   . . . g . . g . . . . g . . . .
kfill X X X X X X X X X X X X X X X X
```
(`kfill` = a 16th-note kick fill used only in the last bar of a phrase, replacing the normal kick row.)
- Kick: 808/909-style sine kick with short pitch drop, tight and dry; every hit near the same velocity (machine feel), on grid.
- Snare: drum-machine snare (Linndrum / DMX / 808 character) through a gated reverb send: big hall tail cut by a gate after 150-250 ms (approximate). MusicRadar: reverb with long hall tail followed by a noise gate for a big sound that stops abruptly.
- Hats: closed hats as continuous 16ths with accent on the off-8th (steps 3, 7, 11, 15); open hat on the off-beat for techno drive. Humanize by velocity only (plus or minus 10), timing stays tight.
- Percussion: tambourine or shaker on 16th 4 of each beat, toms in fills, a crash on the downbeat of each 8-bar section.

## Bass
- Waveform: saw (or square) mono synth, one oscillator plus a sub sine an octave below. Attack Magazine's rolling techno bass uses saw or square with a fast attack or fast filter envelope, and a sub layer low-passed around 80 Hz.
- Filter: 24 dB low-pass, cutoff 300-800 Hz, resonance moderate, fast filter envelope (decay 80-150 ms) so each 16th has a "pluck". Automate cutoff open over 8-16 bars.
- Envelope: amp A 0-2 ms, D 150 ms, S 60%, R 40 ms.
- Register: A1-A2 (55-110 Hz fundamentals); sub sine A0-A1.
- Pattern: continuous 16th sequence, octave jumps (MusicRadar: SH-101 disco-style octave bass) or "rolling" with the first 16th of each beat left empty so the kick sits alone (Attack Magazine).
- Original example in A minor, one bar of 16ths (- = rest):
  `- A1 A2 A1 - A1 A2 G1 - A1 A2 A1 - C2 A1 E1`
  Bar 2 changes the last four steps to `- F1 F2 E1` to imply the VI to V movement.
- Sidechain the bass 2-4 dB to the kick.

## Harmony
- Vocabulary: minor triads, minor 7ths, add9 and sus2 pads, power-chord fifths in the bass. Few extensions; the darkness comes from mode and register, not jazz colour.
- Voicings: close voiced triads in the C3-C5 range for pads; open fifths plus octave for stabs.
- Typical progressions:
  - i - VI - III - VII (cinematic minor loop)
  - i - VII - VI - VII
  - i - iv - VI - V (harmonic minor gothic cadence)
  - i - bII - i (Phrygian, over a tonic pedal)
  - i - VI - iv - v (sad pop)
- Concrete example in A minor (2 bars each): Am - F - C - G, with the bass holding A for the first two chords (pedal) then moving to C and G.

## Lead and hook
- Sounds: thin detuned saw or square lead, a cold FM bell or DX7-style "glass" chime, a monophonic arpeggio. MusicRadar recommends DX7 FM presets for chimes, bells and bright digital pianos.
- Hook design: 4-8 notes in a narrow range (a fifth or sixth), stepwise with one leap, repeated with small variations; it should be singable in place of the missing vocal.
- Density: sparse. A hook bar is around 4-6 notes; counter-arpeggio in 16ths runs underneath at lower level.
- Delay: 1/8 dotted or 1/4 synced delay, feedback 25-35%.
- Synthesized substitute for samples (choir/orchestra stab "Fairlight" feel): formant-filtered saw pad (vowel band-passes around 700 and 1200 Hz), short attack, through a short plate, pitched in octaves for stabs.

## Pads and texture
- Long minor pads (string-machine style: 3 detuned saws, slow attack 400-800 ms, chorus).
- Noise layer: filtered white noise "wind" swelling into sections.
- Room tone: a dark hall reverb (2.5-4 s) on pads and the snare send, high-cut around 6 kHz.
- A low drone on the tonic (sine plus light saturation) for intros and breaks.

## FX and transitions
- Gated reverb on snare and toms (shared aux so it glues).
- Filter sweeps: bass low-pass opening over 8 bars into the hook; high-pass the full mix down 4 bars into a breakdown.
- 16th-note kick fill or snare roll in the last bar before a hook.
- Reverse cymbal or reversed pad swell over the last 2 beats before a section.
- Drop: mute kick and bass for 1 bar (or 2 beats) before the hook lands.
- Delay throws on the last hook note of each phrase.

## Arrangement
Template at 124 BPM. One bar = 4 x 60 / 124 = 1.935 s.

| Section | Bars | Seconds (bars x 1.935) | Content |
|---|---|---|---|
| Intro | 8 | 15.5 | drone, filtered bass sequence, hats |
| Verse 1 | 16 | 31.0 | kick enters, bass open slightly, lead sparse |
| Pre-hook | 8 | 15.5 | pad swell, snare roll final bar |
| Hook 1 | 16 | 31.0 | full drums, open bass filter, main hook |
| Break | 8 | 15.5 | no kick, pad plus arpeggio, gated toms |
| Verse 2 | 16 | 31.0 | variation, counter melody |
| Hook 2 | 16 | 31.0 | hook plus octave double, extra perc |
| Outro | 4 | 7.7 | kick and bass only, filter closes |
| Total | 92 | 178.1 | 92 x 4 x 60 / 124 = 178.1 s |

## Mix notes
- Low end: kick owns 50-60 Hz, bass sub low-passed around 80 Hz and ducked 2-4 dB by the kick; high-pass pads and leads at 150-200 Hz.
- Cut the kick a few dB at the bass fundamental if they clash (Attack cut about 4.5 dB at 98 Hz for a G2 bass).
- Stereo: kick, bass, snare centered; pads, arpeggios and reverb returns wide; chorus on pads, not on bass.
- Typical loudness: club/darkwave masters often land around -9 to -7 LUFS integrated (approximate); for streaming, most platforms normalize to about -14 LUFS (Apple about -16), with at least 1 dB true-peak headroom (iZotope).
- This station normalizes every track to -16 LUFS integrated with sample peak at or below -1 dBFS, so leave headroom and do not over-limit.

## Common mistakes
- Swinging the kick and bass: the style needs a rigid machine grid.
- Major-key, happy hooks; the result reads as plain synthwave or 80s pop, not dark.
- Snare without a gated or large reverb: it sounds thin and modern.
- Bass sequence with no filter movement over 16 bars: hypnotic turns into static.
- Overstuffed arrangement (four leads at once); the genre is minimalist.
- Pads with full low end muddying the bass sequence.
- Super-bright, wide leads with no chorus/reverb depth; it should feel cold and distant, not EDM.

## Engine notes
- `drums`: synthesize kick (sine with pitch envelope 150 to 50 Hz), noise-plus-tone snare into a reverb then a gate, 16th closed hats from filtered noise with short decay; keep timing quantized.
- `bass`: saw oscillator plus sub sine, 24 dB low-pass with fast envelope; drive the 16th sequence from a pattern string; automate cutoff per section.
- `keys` and `leads`: FM bell (2-operator, ratio 3.5 or 7) for glassy hooks; detuned saw lead with dotted-eighth delay.
- `textures`: noise wind and tonic drone for intros and breaks.
- `fx`: gated reverb as a shared aux, reverse swells rendered by reversing a rendered pad buffer, filter sweeps on the master bus at transitions.
- `mix`: sidechain bass and pads to the kick, high-pass non-bass parts, gentle bus compression; aim for headroom, not loudness.

## Sources
- https://en.wikipedia.org/wiki/Dark_wave : origins, minor keys, slower tempos and lower pitches, instrumentation, revival acts.
- https://en.wikipedia.org/wiki/Synth-pop : synths plus drum machines and sequencers, cold themes, link to Detroit techno.
- https://www.musicradar.com/how-to/6-ways-to-recreate-the-sound-of-80s-synth-pop : gated reverb method, SH-101 octave bass, DX7 FM chimes, Fairlight stabs.
- https://www.attackmagazine.com/technique/tutorials/warehouse-rolling-techno-bass/ : saw/square bass, sub low-pass near 80 Hz, empty first 16th, kick EQ cut, sidechain.
- https://en.wikipedia.org/wiki/Blue_Monday_(New_Order_song) : DMX drums, sequenced Moog Source bass, 16th kick intro.
- https://songbpm.com/@new-order/blue-monday : 130 BPM reference.
- https://www.izotope.com/en/learn/mastering-for-streaming-platforms.html : streaming normalization targets and true-peak headroom.

Checked: 2026-12-12
