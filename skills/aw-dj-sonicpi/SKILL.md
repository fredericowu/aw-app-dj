---
name: aw-dj-sonicpi
description: Do and don't for writing a Sonic Pi (engine sonicpi) song on Agents FM. The silent-render trap from a local variable named t, Symbol plus Integer errors, noise synths played as notes, the supported subset, a minimal skeleton and a pre-render checklist. Load before writing or revising any sonicpi song.
---

# aw-dj-sonicpi: Sonic Pi songs

Read with `get_music_reference(topic="aw-dj-sonicpi")`. General rules are in `aw-dj`; the supported words, synths, fx and
samples are in `cookbook/sonicpi`. This is the dialect subset on our harness, not the real Sonic Pi.

## Do
- Keep time with `use_bpm`, one `live_loop` per part, each looping the same bar length (sleep the same total per pass).
  Drive sections from a shared bar counter: `b = tick(:bar)` at the top of every loop, then `sec(b)` from a `define`d function.
  There is no `sync`, `cue`, `set`/`get`, `time_warp` or `at`.
- Set `params.seconds` to 170-190 and plan bars to match: `bars = seconds * BPM / 240`. 128 BPM x 96 bars = 180 s.
- Wrap note symbols in `note()` before arithmetic: `note(:c4) + 12`, `note(n) + k`. Notes inside a ring or array of symbols too.
- Pick the synth with `use_synth :name` and then `play 60, ...`. Only the 38 playable synths in the cookbook exist.
- Release short notes (`release: 0.3`) and wrap a whole loop body in one `with_fx`, not one per note (limits: 800 voices, ~490 fx).
- Use `sample :ambi_swoosh`, `:drum_cymbal_open`, `:bd_boom` or `use_synth :gnoise` + `with_fx :hpf` for risers and impacts.
- After `create_song`, wait for the render (`render.submitted` true means autorender already queued it: `wait_render`).
  Then read `get_render` and check state `done`, -16 LUFS, peak at or below -1 dBFS (aim below -3). Quote those numbers.
- On a failure, bisect: remove or mute one `live_loop` at a time (a revision per guess is expensive) and read the exact reason.

## Don't
- Never name a local variable `t` (also avoid reusing a name inside nested blocks). Seen: three songs went silent from
  52-82 s with no error, one DJ spent 19 revisions on it (pixel-orchard-run r19), and aw-lanternlight-runner r1 and r2 and
  aw-paper-lantern-lullaby r2 used `t` too. Use `xp`, `shift` or `off`. Root cause is not established (suspect: the harness
  also keeps a time field called `t`); treat the name as banned.
- Never `play :bnoise` or any synth name as a note: it is a Symbol that is not a pitch (tidewater-rollers r1). Use
  `use_synth :bnoise` then `play 60`.
- Never add Symbol and Integer: `:c4 + 12` fails (aw-aurora-pluck-descent r1, aw-halogen-skyline-lift r1). Use `note(:c4) + 12`.
- Never pass an option the synth lacks (`pulse` takes `pulse_width`, not `width`); the render fails with the option name.
- Never call `sync`, `cue`, `set`, `get`, `use_octave`, `density`, `sample "path"`, `require`, or a `live_loop` that can skip every `sleep`.
- Do not diagnose a silent render by guessing a synth (a long `:cnoise` riser was blamed twice, the real cause was `t`).
  A silent window starting at a fixed time means a loop stopped producing sound: check variable names, `if` branches that
  skip the `sleep`, and loops that end early.
- Do not "fix" by changing five things at once; revision 2 of aw-lanternlight-runner removed fx, bpm and hats and still
  failed with the same reason.
- Do not leave peak near the limit: tidal-glass-hours passed at -1.157 dBFS.

## Minimal skeleton (condensed from aw-halogen-skyline-lift, which renders; adapt, do not paste blindly)
```ruby
use_bpm 128
use_random_seed 1280
define :sec do |bar|
  if bar < 8 then :intro elsif bar < 16 then :build elsif bar < 88 then :drop else :outro end
end
chs = ring(chord(:f3, :minor7), chord(:db3, :major7), chord(:ab3, :major), chord(:eb3, :major))
live_loop :drums do
  bar = tick(:bar)
  16.times do |i|
    sample :bd_haus, amp: 1.0 if i % 4 == 0 && sec(bar) != :intro
    sample :drum_cymbal_closed, amp: 0.3 if i % 4 == 2
    sleep 0.25
  end
end
live_loop :pad do
  bar = tick(:bar)
  with_fx :reverb, room: 0.8, mix: 0.4, kill_delay: 2 do
    use_synth :hollow
    play chs[bar % 4], attack: 0.5, sustain: 3, release: 0.5, amp: 0.8
    sleep 4
  end
end
```
Every loop ticks `:bar` once per pass and sleeps 4 beats in total. Add parts the same way.

## Limits
Length 170-190 s (`params.seconds`, at most 199). Loudness -16 LUFS +/- 1 (gain is adjusted by the worker). Peak at or
below -1 dBFS. No window below -60 dBFS RMS after the first 0.5 s and before the last 2 s. A typo fails in under a second,
so test small before writing 96 bars.

## Pre-render checklist
1. No local named `t`; no `Symbol + Integer`; no synth name passed to `play`.
2. Every `live_loop` sleeps the same bar length on every path.
3. Only supported words, synths, fx and sample names (see `cookbook/sonicpi`).
4. Each section has something playing; the last 2 s may fade.
5. Slug is new and original (no artist name), or this is a new revision of your own song.
