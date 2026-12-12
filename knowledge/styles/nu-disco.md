# Nu-Disco
Nu-disco (here including the synth "night-drive" strand that grew into synthwave) is disco and Italo/space disco rebuilt with drum machines and analog-style synths: four-on-the-floor kick with offbeat open hats, a busy octave-hopping or funky bassline, chord stabs and arpeggios from analog polysynths, and long filter-driven builds. It is groovy and nostalgic; the bassline and the hat swing carry it.

## Tempo and swing
- Typical: 110-122 BPM. NI's disco tutorial builds at 115; Attack's Daft Punk analysis has "Da Funk" at 111; songbpm lists "Get Lucky" at 116, "Coma Cat" at 119 and "Inspector Norse" at 120.
- Extremes: ~100-108 for slow, boogie or "night-drive" tracks; synthwave proper runs 80-118 and sometimes 128-140 (Wikipedia, synthwave); songbpm lists "Nightcall" at 91.
- Default for this station: 116 BPM (one bar = 2.069 s).
- Swing: light 16th swing, about 53-58% in MPC terms (approximate), on hats, tambourine and guitar-like stabs; the kick straight. NI adds an extra snare "just after the last 16th note" for a swung feel. Synthwave variants are straight.

## Keys and modes
- Minor keys with dorian colour are the norm: E minor (NI's disco example, "Around the World" per Attack), G minor ("Da Funk" per Attack), F# minor ("Get Lucky" per songbpm), A minor.
- Dorian (raised 6th) gives the funky i7 - IV7 movement; Attack notes the "Around the World" bass uses A dorian, a mode of E minor.
- Major keys and mixolydian appear in sunnier, Balearic and space-disco tracks.
- Why: minor/dorian keeps it cool and nocturnal, and the 7th chords give the disco sophistication.

## Drums
Legend: X = accent (velocity 110-127), x = normal (80-100), g = ghost (30-55), o = open hat, . = rest.

Pattern A, disco groove (open hat on every offbeat, snare on 2 and 4, as in NI's disco tutorial):
```
step  1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16
kick  X . . . X . . . X . . . X . . .
snare . . . . X . . . . . . . X . . g
clap  . . . . x . . . . . . . x . . .
chat  x . . g x . . g x . . g x . . g
ohat  . . o . . . o . . . o . . . o .
tamb  g x g x g x g x g x g x g x g x
```
Pattern B, night-drive / synthwave variant (straight, bigger snare, tom fill on the last beat):
```
step  1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16
kick  X . . . X . . . X . . . X . . .
snare . . . . X . . . . . . . X . . .
chat  x . x . x . x . x . x . x . x .
clap  . . . . x . . . . . . . x . . .
tom   . . . . . . . . . . . . x . x x
cowb  . . . . . . . . . . . g . . . .
```
- Velocity shape: closed hat on the beat x, ghosted 16ths before the offbeat; open hats 90-105; tambourine alternates g and x; snare 105-120 with a ghost on step 16 leading into the next bar.
- Humanize: tambourine and hats +-3 to 6 ms, snare 0-5 ms late for a laid-back backbeat; kick on grid.
- Closed hat plays on each beat and the open hat between beats in NI's example; choke the open hat with the next closed hat.
- Synthwave snares are big: a gated room or plate reverb (150-300 ms, hard cut) on the snare is the classic 1980s sound (approximate, genre convention).

## Bass
- Waveform: saw or pulse (25-40% width) through a 24 dB low-pass for synth-bass; a plucked "electric bass" substitute uses a short-decay low-passed saw plus a click.
- Filter: cutoff 300-1200 Hz, resonance 0.2-0.45, filter envelope +600 to +1500 Hz, decay 60-120 ms so each note "quacks".
- Envelope: attack 1-2 ms, decay 100-180 ms, sustain 20-40%, release 20-40 ms; very short note releases give the funk feel (convention, approximate).
- Register: E1-E3. Octave jumps span the full range.
- Rhythm options:
  - Octave-skipping: low note on the beat, octave up on the offbeat (NI disco example). Attack: the "Something About Us" bass plays only roots in octaves, hitting with the kick plus occasional octaves between kicks.
  - Kick-locked root: bass note on every kick, rest on the first 16th ("Da Funk" per Attack).
  - Pushed changes: chord changes land one 16th early ("Around the World" per Attack), plus glides into target notes and low-velocity dead notes.
- Original line in E dorian, Em7 bar then A7 bar (pushed change on step 16; "g" suffix = ghost):
```
step  1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16
bar1  E1 . E2 . E1 . E2 D2g E1 . E2 . G1 . B1 A1
bar2  . . A2 . A1 . A2 G2g A1 . A2 . C#2 . D2 E1
```

## Harmony
- Vocabulary: m7, m9, dominant 7 and 9, maj7, 6 and m6 chords, slash chords (D/B, C/A as in NI's example), sus4 resolving to major.
- Voicings: keys often omit the fifth and the low root (NI's chords are voiced without fifths; Attack notes the Rhodes chords leave the low root to the bass). Strings in octaves or open fifths; brass-like stabs as tight triads.
- Typical progressions:
  - i7 - IV7 (dorian funk vamp)
  - i - VII/V - VI (NI's Em - D/B - C/A)
  - i - III - IV (NI's chorus loop Em - G - A)
  - i - i - VI - v (Attack's "Around the World" chorus: Em Em C Bm)
  - ii7 - V7 - Imaj7 - vi7 (brighter, boogie)
- Concrete example in F# minor (dorian), 1 bar each, 4-bar loop: F#m9 | B9 | F#m9 | Dmaj7 - E6.
  Voicings: F#m9 = A3 C#4 E4 G#4; B9 = A3 C#4 D#4 F#4; Dmaj7 = A3 C#4 F#4; E6 = G#3 C#4 E4.

## Lead and hook
- Leads: Italo-style saw/square with chorus, sync lead, mono portamento lead, Rhodes-like keys, string-machine lines, arpeggiated 16th sequences.
- Hook: 2 or 4 bars, often interlocking with the bass (Attack: the lead doubles the bass rhythm or fills its gaps). Density 6-12 notes per bar for arp/riff hooks, 3-5 for sung-style toplines.
- Call and response: string or brass-like stab answers a keys or guitar-substitute riff; a muted "guitar" line interlocks around the bass hits (Attack on "Something About Us").
- Guitar substitute: Karplus-Strong plucks muted with a short decay, 16th "chicken scratch" on the offbeats, band-passed 800-3000 Hz.
- Vocal substitutes: talkbox/vocoder-like lead (saw through a formant filter bank moving between vowels), or a string-machine pad with a slow formant sweep.

## Pads and texture
- String machine: 2-3 saw oscillators with ensemble chorus, low-pass 3-6 kHz, attack 200-500 ms.
- Space disco: slow arpeggios with long delays, sweeping phaser on pads, occasional noise "wind".
- Night-drive: dark low-passed pads, long hall reverb, a sub-heavy synth bass and a gated snare; tape-like warble (pitch LFO 0.3-0.6 Hz, +-5 cents).

## FX and transitions
- Filter disco: a low-pass sweeping over the whole loop (Wikipedia cites "One More Time" as filter disco). Automate the master music bus low-pass from ~300 Hz to fully open across 8-16 bars.
- Sidechain: lighter than other house: 2-4 dB on pads and strings, 3-6 dB on bass; attack 1-5 ms, release 150-220 ms at 116 BPM.
- Phaser on strings or full loop for transitions; tempo delay (1/8 dotted) on leads.
- Risers: string swells, rising arps, snare/tom fills in the last bar; tambourine roll in 16ths.
- Breakdown: drop kick and bass, keep strings and keys, bring the bass back with a pickup fill.

## Arrangement
Template at 116 BPM: one bar = 4 x 60/116 = 2.069 s; 8 bars = 16.55 s; 16 bars = 33.10 s.

| Section | Bars | Seconds | Content |
|---|---|---|---|
| Intro | 8 | 8 x 4 x 60/116 = 16.55 | drums + filtered loop, filter opening |
| Verse 1 | 16 | 33.10 | bass, keys, guitar substitute |
| Chorus 1 | 16 | 33.10 | + strings, lead hook, open hats |
| Break | 8 | 16.55 | no kick, strings and keys, bass pickup |
| Verse 2 | 8 | 16.55 | groove returns, new counter-line |
| Chorus 2 | 16 | 33.10 | full hook, extra arp layer |
| Outro | 16 | 33.10 | filter closes, strip to drums + bass |
| Total | 88 | 88 x 4 x 60/116 = 182.1 s | |

Nu-disco favours pop-style song structure more than French house (Wikipedia); long repetitive sections evolve through filters and small changes.

## Mix notes
- Low end: kick 50-70 Hz, bass fundamental 41-165 Hz (E1-E3). Because the bass is busy, keep the kick short (150-250 ms) and give the bass the space between kicks; light ducking.
- High-pass keys, strings and guitar substitutes at 120-180 Hz; scoop 300-500 Hz on keys if boxy.
- Stereo: mono below ~120 Hz; strings and pads wide; guitar substitute and tambourine panned opposite each other.
- Bus compression on drums (2-3 dB) for a glued, tape-like feel; gentle saturation.
- Club reference loudness: charting dance tracks measure about -6 to -11 LUFS integrated with true peaks near 0 dBTP (iZotope); disco-leaning tracks often keep more dynamics (approximate).
- Station rule: this station normalizes every track to -16 LUFS integrated with sample peak at or below -1 dBFS, so leave headroom and do not over-limit.

## Common mistakes
- Straight, stiff hats and tambourine with no swing or velocity variation.
- Bassline with long sustained notes: it needs short, plucky notes, octaves and ghost notes.
- Bass and kick both long and loud, masking each other.
- EDM-style heavy sidechain pumping on everything, which kills the disco bounce.
- Harmony stuck on triads; disco needs 7ths, 9ths and slash chords.
- Overuse of retro clichés (constant gated snare, nonstop arps) without a real hook.
- Filter sweeps with no destination: every sweep should land on a section change.
- Over-bright synth stack: the style is warm; tame 3-6 kHz harshness.

## Engine notes
- Kick: sine 120 -> 50 Hz over 40 ms, short decay; snare: noise + 180-220 Hz tone, optional gated reverb; open hat: high-passed noise 300 ms; tambourine: band-passed noise bursts with jingle partials; see cookbook `drums`.
- Bass: pulse or saw, 24 dB low-pass with snappy envelope, octave patterns generated from chord roots; see cookbook `bass`.
- Keys and strings: FM electric piano and a chorus-ensemble string machine; see cookbook `keys` and `textures`.
- Guitar substitute: Karplus-Strong pluck with damping; talkbox substitute: formant filter bank on a saw; see cookbook `leads`.
- Filter-disco sweeps and phaser moves as automation curves on a music bus; see cookbook `fx` and `mix`.

## Sources
- https://en.wikipedia.org/wiki/Nu-disco : UK mid-1990s origins, Italo/space disco influence, filter disco, synth strand that grew into synthwave, key artists and releases.
- https://en.wikipedia.org/wiki/Synthwave : synthwave origins, 80-118 and 128-140 BPM, Drive soundtrack and Nightcall.
- https://www.native-instruments.com/blogs/blog/disco : 115 BPM, kick/snare/closed and open hat placement, octave-skipping bass, chords without fifths and slash chords, strings and brass.
- https://www.attackmagazine.com/technique/passing-notes/daft-punk-basslines-the-ultimate-guide/ : Da Funk G minor 111 BPM, kick-locked bass, pushed changes, glides, dead notes, octave roots, interlocking lead.
- https://songbpm.com/@daft-punk/get-lucky : 116 BPM, F# minor.
- https://songbpm.com/@tensnake/coma-cat : 119 BPM.
- https://songbpm.com/@todd-terje/inspector-norse : 120 BPM, key G.
- https://www.izotope.com/en/learn/dance-electronic-analysis : measured loudness of charting dance tracks.
Checked: 2026-12-12
