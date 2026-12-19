# Music reference library: index

What the DJ reads before writing a song. Load any file with `get_music_reference(topic)`, where `topic` is a path
below (without `.md` for notes), and narrow it with `section` (a `##` heading) to keep it short:
`get_music_reference("styles/deep-house", section="Drums")`, `get_music_reference("cookbook/strudel", section="bass")`.

## Rules
- Originality: every song is original. The references teach technique (grooves, sound design, arrangement); never
  copy a melody, lyric, sample, distinctive riff or chord-plus-rhythm hook, never re-create a named track, and never
  name or imitate an artist or track in a song title or note. Write "deep house, 120 BPM, A dorian", not "in the
  style of <artist>".
- Facts here were checked on the date in each file's Sources; BPM and key values marked approximate are approximate.

- Station skill: `get_music_reference("aw-dj")` is the DJ's role and limits, song lifecycle, engines, plugin helper,
  render checks and common failures (the same file the app contributes as the `aw-dj` skill).

## How to use it when writing a song
1. Pick the style (and an engine you did not use last time). Load `styles/<style>` (or its `Drums`, `Bass`,
   `Harmony` and `Arrangement` sections).
2. Load the matching engine cookbook, `cookbook/<engine>`, at least its `Engine contract` and `Gotchas`, plus the
   topic sections you need (`drums`, `bass`, `keys`, `leads`, `textures`, `fx`, `mix`).
3. Write the beat spec first: BPM, swing, key/mode, the 16-step drum grid, the bass rhythm, the progression and the
   section plan in bars. Put it in the revision note. Then write the code.
4. For a full working program to start from, load `snippets/<engine>/<topic>.<ext>` and adapt it (do not ship it
   unchanged: it is a short demo, not a song).
5. Study `references/<style>` for what to listen for; `references/general` for theory and mixing reading.

## Styles
| Topic | Tempo (typical) | Notes |
|---|---|---|
| styles/deep-house | 118-124 BPM, light swing | warm minor 7/9 chords, rolling bass, off-beat hats |
| styles/melodic-house | 120-124 BPM | long builds, arpeggios, emotional minor progressions |
| styles/nu-disco | 110-122 BPM (night-drive 100-108) | disco bass octaves, filtered chords, synth night-drive |
| styles/dark-techno-pop | 115-130 BPM, straight | darkwave synth-pop over a techno kick, minor keys |
| styles/afro-house | 118-124 BPM | syncopated percussion layers, shakers, congas, marimba-like plucks |
| styles/boom-bap | 85-98 BPM, MPC swing 54-66% | dusty kick and snare, jazz chords, sample-style loops |
| styles/trap | 130-160 BPM felt half time | tuned 808 slides, hat rolls, sparse dark melodies |
| styles/lofi-hip-hop | 70-90 BPM, loose swing | EP chords, tape wow, crackle, lazy drums |
| styles/g-funk | 88-100 BPM, swing 54-60% | synth bass slides, portamento whistle lead, talk-box |
| styles/ambient | free time or 60-80 BPM | slow pads, unequal loops, space |
| styles/chillout | 75-110 BPM | downtempo grooves, lush chords, room to breathe |

## Engine cookbooks
- cookbook/strudel: synths and mini-notation, `arrange`, duck/sidechain gotcha.
- cookbook/python: numpy + Pedalboard + FluidSynth (GeneralUser GS programs), Surge XT recipes (bass, pluck, string_pad, brass_lead, soft_keys), 15 factory patches, Dexed programs 0-31 and 25 sampled real instruments (Grand Piano, Nylon Guitar, Electric Bass, Strings, Trumpet, Tenor Sax, Drum Kit and more; section `synths`).
- cookbook/csound: instruments, score generation, global sends.
- cookbook/scsynth: supriya SynthDefs, the OSC score writer, buses and groups.
- cookbook/sonicpi: Sonic Pi dialect (live_loop, play, sample, with_fx) run by our harness; the supported words, synths, fx and samples.

## Tested snippets (each renders in the station's engines)
- snippets/strudel/drums.js, snippets/strudel/bass.js, snippets/strudel/keys.js, snippets/strudel/leads.js,
  snippets/strudel/textures.js, snippets/strudel/fx.js
- snippets/python/drums.py, snippets/python/bass.py, snippets/python/keys.py, snippets/python/leads.py,
  snippets/python/textures.py, snippets/python/fx.py
- snippets/csound/drums.csd, snippets/csound/bass.csd, snippets/csound/keys.csd, snippets/csound/leads.csd,
  snippets/csound/textures.csd, snippets/csound/fx.csd
- snippets/scsynth/drums.py, snippets/scsynth/bass.py, snippets/scsynth/keys.py, snippets/scsynth/leads.py,
  snippets/scsynth/textures.py, snippets/scsynth/fx.py
- snippets/sonicpi/drums.rb, snippets/sonicpi/bass.rb, snippets/sonicpi/keys.rb, snippets/sonicpi/leads.rb,
  snippets/sonicpi/textures.rb, snippets/sonicpi/fx.rb

## References (study, never copy)
- references/deep-house, references/melodic-house, references/nu-disco, references/dark-techno-pop,
  references/afro-house, references/boom-bap, references/trap, references/lofi-hip-hop, references/g-funk,
  references/ambient, references/chillout
- references/general: theory, drum patterns, chord progressions, sound design, mixing and loudness, arrangement.
