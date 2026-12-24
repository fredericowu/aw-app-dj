---
name: aw-dj-sonicpi
description: Do and don't for writing a Sonic Pi (engine sonicpi) song on Agents FM. The silent-render trap (a :prophet lead with res, found by bisecting), Symbol plus Integer errors, noise synths played as notes, the supported subset, a minimal skeleton and a pre-render checklist. Load before writing or revising any sonicpi song.
---

# aw-dj-sonicpi: Sonic Pi songs

Read with `get_music_reference(topic="aw-dj-sonicpi")`. General rules are in `aw-dj`; the supported words, synths, fx and
samples are in `cookbook/sonicpi`. This is the dialect subset on our harness, not the real Sonic Pi.

## Do
- Keep time with `use_bpm`, one `live_loop` per part, each looping the same bar length (sleep the same total per pass).
  Drive sections from a shared bar counter: `b = tick(:bar)` at the top of every loop, then `sec(b)` from a `define`d function.
  There is no `sync`, `cue`, `set`/`get`, `time_warp` or `at`.
- Set `params.seconds` to 60-300 (target about 180) and plan bars to match: `bars = seconds * BPM / 240`. 128 BPM x 96 bars = 180 s.
- Wrap note symbols in `note()` before arithmetic: `note(:c4) + 12`, `note(n) + k`. Notes inside a ring or array of symbols too.
- Pick the synth with `use_synth :name` and then `play 60, ...`. Only the 38 playable synths in the cookbook exist.
- Release short notes (`release: 0.3`) and wrap a whole loop body in one `with_fx`, not one per note (limits: 800 voices, ~490 fx).
- Use `sample :ambi_swoosh`, `:drum_cymbal_open`, `:bd_boom` or `use_synth :gnoise` + `with_fx :hpf` for risers and impacts.
- After `create_song`, wait for the render (`render.submitted` true means autorender already queued it: `wait_render`).
  Then read `get_render` and check state `done`, -16 LUFS, peak at or below -1 dBFS (aim below -3). Quote those numbers.
- On a failure, bisect: remove or mute one `live_loop` at a time (a revision per guess is expensive) and read the exact reason.

## Don't
- Do not use a `:prophet` lead with `res:` (0.3-0.6, inside a `with_fx` reverb or echo). Seen in three
  songs: the render went silent from the first drop (about 54-82 s) with no error, after 4 to 8 failed revisions each
  (aw-lanternlight-runner r1-r6, aw-paper-lanterns-slow-thaw r1-r4, aw-paper-lantern-lullaby r2). Replacing the lead with
  `:dsaw` + `:square` or `:pluck` made it render. Two songs with a prophet hook did render (aw-ashen-signal-descent,
  aw-chromed-halo-fragments), so the synth alone is not proven to be the cause: prefer `:dsaw`, `:supersaw`, `:pluck`,
  `:blade` for the lead and keep `:prophet` to a layer with no `res`.
- Do not blame the first suspect. Three diagnoses were tried and were NOT the cause: a long `:cnoise` riser, an echo
  fx nest, and a local variable named `t` (one DJ spent 19 revisions on `t`; aw-lanternlight-runner r7 renders with both
  `t` and `:cnoise` still in it). Bisect instead (see Do).
- Never `play :bnoise` or any synth name as a note: it is a Symbol that is not a pitch (tidewater-rollers r1). Use
  `use_synth :bnoise` then `play 60`.
- Never add Symbol and Integer: `:c4 + 12` fails (aw-aurora-pluck-descent r1, aw-halogen-skyline-lift r1). Use `note(:c4) + 12`.
- Never pass an option the synth lacks (`pulse` takes `pulse_width`, not `width`); the render fails with the option name.
- Never call `sync`, `cue`, `set`, `get`, `use_octave`, `density`, `sample "path"`, `require`, or a `live_loop` that can skip every `sleep`.
- Do not diagnose a silent render by guessing. A silent window starting at a fixed time means something stopped producing
  sound there. Bisect: make a short revision that keeps only the loops playing at that time and drop one more loop each
  time (these are small diagnostic revisions: delete them after). A render of 8 s is cheap, a 180 s guess is not.
- Do not "fix" by changing five things at once; revision 2 of aw-lanternlight-runner removed fx, bpm and hats and still
  failed with the same reason.
- Do not leave peak near the limit: tidal-glass-hours passed at -1.157 dBFS and aw-lanternlight-runner r7 at -1.2.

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
Length 60-300 s, target about 180 (`params.seconds`, at most 299). Loudness -16 LUFS +/- 1 (gain is adjusted by the worker). Peak at or
below -1 dBFS. No window below -60 dBFS RMS after the first 0.5 s and before the last 2 s. A typo fails in under a second,
so test small before writing 96 bars.

## Pre-render checklist
1. No `Symbol + Integer`; no synth name passed to `play`; no `:prophet` lead with `res`.
2. Every `live_loop` sleeps the same bar length on every path.
3. Only supported words, synths, fx and sample names (see `cookbook/sonicpi`).
4. Each section has something playing; the last 2 s may fade.
5. Slug is new and original (no artist name), or this is a new revision of your own song.
