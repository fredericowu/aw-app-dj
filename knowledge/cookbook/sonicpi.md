# Sonic Pi cookbook

Engine: `song.rb` is a Sonic Pi program, run by our harness (`sonicpi-harness/render.rb`) on the real Ruby interpreter in
virtual time. It writes an OSC score that the offline `scsynth -N` stage renders with Sonic Pi's own compiled synth
defs (Sonic Pi 3.2.2) and its CC0 samples. It is not the Sonic Pi server: there is no realtime, no GUI, no network.
A program that uses a word outside the subset below fails the render at once, naming the word and the line.
Load a demo with `get_music_reference("snippets/sonicpi/<topic>.rb")`.

## Engine contract
- Files: one `.rb` entry (`create_song(engine="sonicpi", files={"song.rb": ...})`). `params.seconds` is the song
  length (a new song stores 180; the render fallback is 60). Nothing in Sonic Pi ends a song, so the harness stops at
  `seconds` and fades the last 3 s itself. The render adds 0.5 s of tail: keep `seconds` at or under 199.
- Time is virtual and exact: `sleep n` waits n beats (`use_bpm`, default 60). `live_loop :name do ... end` repeats
  and must `sleep` somewhere in every pass, or the render stops with "runs without a sleep". `in_thread` runs once.
  A `live_loop` starts at the time it is defined; `delay: beats` starts it later.
- Same source and seed give the same score bytes. `use_random_seed n` restarts a thread's random stream; every
  loop has its own seeded stream, so `rrand`, `choose`, `one_in`, `dice`, `shuffle` repeat exactly.
- The subset, everything else is "unknown word":
  - time and state: `sleep`/`wait`, `use_bpm`, `with_bpm`, `use_synth`, `with_synth`, `use_synth_defaults`, `use_transpose`,
    `use_random_seed`, `set_volume!`, `live_loop`, `in_thread`, `loop`, `stop`, `define`, `puts`.
  - sound: `play`, `play_pattern`, `play_pattern_timed`, `play_chord`, `sample`, `sample_duration`, `with_fx`
    (option `kill_delay`, in seconds, default 1), `control` (the node `play`, `sample` or `with_fx` returned).
  - numbers and lists: `rand`, `rrand`, `rand_i`, `rrand_i`, `dice`, `one_in`, `choose`, `shuffle`, `ring`, `knit`,
    `range`, `line`, `spread`, `tick`, `look`, `note`, `note_range`, `scale`, `chord`, `midi_to_hz`, `hz_to_midi`;
    on lists and rings `.choose .pick .ring .mirror .reflect .reverse .rotate .take .drop .shuffle .tick .look`.
  - plain Ruby: variables, `if`/`unless`/`case`, `times`, `each`, `map`, `while`, blocks, `define`d functions, and the
    constants `Math Float Integer Rational Array Hash String Symbol Range Numeric`. No `require`, files, `system`, `eval`,
    `send`, `::`, backticks, globals, `class` or `module`; the sandbox has no network and no data either way.
- Not in the subset: `sync`/`cue`, `set`/`get`, `time_warp`, `at`, `density`, `use_octave`, `sample "path"` (only
  `sample :name`), `start:`/`finish:`/`beat_stretch`, live coding, MIDI, OSC, `load_sample`, `with_fx` names `record`,
  `scope_out`, `sound_out`.
- Synths (96 compiled defs, 38 playable): beep blade bnoise chipbass chiplead chipnoise cnoise dark_ambience dpulse dsaw
  dtri dull_bell fm gnoise growl hollow hoover mod_dsaw mod_fm mod_pulse mod_saw mod_sine mod_tri noise piano pluck
  pnoise pretty_bell prophet pulse saw square subpulse supersaw tb303 tech_saws tri zawa. Options are the def's own
  (`note`, `amp`, `pan`, `attack`, `decay`, `sustain`, `release`, `cutoff`, `res`, `detune`, ... plus `*_slide`); an
  option the synth does not have fails the render. `cutoff` is a MIDI note number, as in Sonic Pi.
- Fx (`with_fx :name, opts do ... end`): autotuner band_eq bitcrusher bpf compressor distortion echo eq flanger gverb
  hpf ixi_techno krush level lpf mono nbpf nhpf nlpf normaliser nrbpf nrhpf nrlpf octaver pan panslicer ping_pong
  pitch_shift rbpf reverb rhpf ring_mod rlpf slicer tanh tremolo vowel whammy wobble.
- Samples (165, all CC0, unmodified): `bd_*`, `sn_*`, `drum_*`, `elec_*`, `perc_*`, `tabla_*`, `loop_*` (amen,
  breakbeat, compus, garzul, industrial, tabla, ...), `ambi_*`, `bass_*`, `guit_*`, `glitch_*`, `mehackit_*`,
  `vinyl_*`, `misc_*`. A wrong name fails with "unknown sample". Options are those of the basic players:
  `rate amp pan attack release lpf hpf`.

## drums
- Kick `sample :bd_haus` (also `bd_fat`, `bd_tek`, `bd_808`), snare `sn_dub` / `drum_snare_hard`, hats
  `drum_cymbal_closed`, open hat `drum_cymbal_open`, ticks `elec_tick`, claps and snaps `perc_snap`.
- A 16th grid: `16.times do |i| ... sleep 0.25 end` inside one `live_loop` keeps kick, snare and hat in step.
- Euclidean hats: `pat = spread(5, 8)` then `pat[i]` is true or false per step.
- Humanise with `rrand(0.25, 0.45)` amp and `pan: rrand(-0.3, 0.3)`; the stream is seeded, so it repeats.
- Tested program: snippets/sonicpi/drums.rb

## bass
- `use_synth :tb303` with `cutoff: rrand(70, 100), res: 0.8, release: 0.2`; `:fm` and `:subpulse` are other bass voices, and a
  second `:beep` one octave down thickens it.
- Keep one bass note at a time: `release` shorter than the step, or notes pile up and the mix muddies.
- Write riffs as MIDI numbers or a `ring` of note symbols and `tick` through it.
- Tested program: snippets/sonicpi/bass.rb

## keys
- `:piano` for chords (release 2 to 3 s), `:pluck` for arpeggios, `:pretty_bell` and `:dull_bell` for bells.
- `chord(:a3, :minor7)`, `scale(:c4, :major)` give rings of MIDI notes you can `tick` or index; `play chord(...)`
  plays all the notes at once.
- Tested program: snippets/sonicpi/keys.rb

## leads
- `:prophet` (res .6 to .8), `:supersaw`, `:blade` (a vibrato lead) and `:dsaw`; pick notes from
  `scale(:a3, :minor_pentatonic, num_octaves: 2)` with `.choose` or `.tick`.
- Sweep a filter by changing `cutoff` per note inside a `times` loop (a number from 60 to 110).
- A melody that repeats must not use `choose`: write it out as a list of `[note, beats]` pairs.
- Tested program: snippets/sonicpi/leads.rb

## textures
- Pads: `:hollow`, `:dark_ambience`, `:growl` (low), long `attack` and `release`, inside `with_fx :reverb, room: 0.9`.
- Noise beds: `sample :vinyl_hiss`, `:ambi_lunar_land`, `:ambi_drone`; `sleep sample_duration(:x)` loops one exactly.
- Tested program: snippets/sonicpi/textures.rb

## fx
- Nest `with_fx` blocks: the inner one sees the sound first. `:echo` (phase in beats), `:wobble`, `:slicer`,
  `:flanger`, `:bitcrusher`, `:distortion`, `:ping_pong`, `:reverb`, `:gverb`.
- `with_fx` inside a `live_loop` starts a new effect every pass and frees it 1 s after the block ends; a tail
  longer than that needs `kill_delay: 3`.
- Tested program: snippets/sonicpi/fx.rb

## mix
- The whole song goes through Sonic Pi's own mixer (high-pass 22 Hz, limiter) and the render normalises loudness
  afterwards, so balance with `amp:` between layers, not overall level. Typical: kick 1.0, snare .7, hats .2 to .45,
  bass .9, pads .6 to .8, leads .35 to .7.
- A reverb on every voice washes out the drums: put `with_fx :reverb` around the pad and lead blocks only.

## Gotchas
- Every `live_loop` must sleep; an empty loop or a loop whose `if` skips every `sleep` stops the render.
- Loops do not stay in step by themselves: give each the same bar length (sleep the same total per pass) and drive
  sections from a `tick(:bar)` counter, as the seed song Amber Static does. There is no `sync`.
- Many long notes at once: more than 800 voices at a time fails the render. Release short notes.
- At most about 490 fx instances at once; a `with_fx` in a 0.25-beat loop each pass is wasteful: wrap the whole loop body once.
- The harness checks words before it plays anything, so a typo at the end of a long song fails in under a second.
- `puts` goes to the render log only (first 200 lines).
