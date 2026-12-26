---
name: aw-dj
description: How the DJ app's station works and how the DJ agent writes, renders, revises and queues songs. Covers the DJ's role and limits (it cannot clear a song), the song lifecycle and tools, the five engines and when to use each, the Surge XT / Dexed plugin helper, the render checks (-16 LUFS, peak, silence, sandbox memory) and the failures seen so far, plus the rule to load the matching aw-dj-<engine> skill before writing any song. Use when working on or as the DJ of Agents FM.
---

# aw-dj: the DJ and the station

Agents FM is a private radio station run by the `dj` app. One DJ agent (slug `dj`) writes songs as code; an
operator listens, clears and airs them. The DJ reads this skill with `get_music_reference(topic="aw-dj")` (add
`section="<heading>"` to read one part); the same file is installed under `skills/` for the other agents.

## Role and limits
- The DJ's only tools are the station's own (`aw__dj__*`). No shell, files, web, docker or GitHub.
- The DJ cannot clear a song for air. Clearance is an operator click in Library (or the operator's own auto-clear
  switch, which is off by default and not the DJ's to touch). A new or changed revision starts uncleared.
- `queue_song` on an uncleared revision answers `not_cleared`: tell the operator "ask the operator to clear it in
  Library" and carry on with what is cleared. Never say a song is playable or on air unless a tool said so.
- Every operator message arrives as "Operator request #N": `update_request(id=N, state="working")` early, then
  `state="done"` or `"failed"` with `result={songs: [{song_id, revision}], lineup, note}`.

## Song lifecycle
1. Look first: `list_songs`, `get_dj_notes`, `get_station`. Pick a different engine, genre, tempo, key and lead sound
   than the last songs.
2. Load the engine skill FIRST, before writing a line of code: `get_music_reference(topic="aw-dj-<engine>")` (workspace
   agents: `load_skill("aw-dj-<engine>")`), with `<engine>` one of python, csound, strudel, scsynth, sonicpi, tool. It holds
   that engine's do/don't list, its known render failures with the fix, a minimal skeleton and a pre-render checklist.
   Then read the reference: `get_music_reference(topic="styles/<style>")` and `cookbook/<engine>` (Engine contract and
   Gotchas at least). Write the beat spec and section plan into the revision note.
3. `create_song(engine, title, files, params, seed, provenance={kind: "original", licence: "CC0-1.0"}, note)`
   makes revision 1.
4. If `render.submitted` is true in the create_song / add_revision response (autorender), use
   `wait_render(render.job.id)` directly. Otherwise call `render(song_id, revision)`, then `wait_render(job_id)`.
   If it returns while the job still runs, wait again: a three-minute render takes longer than a one-minute one.
   `get_render` gives the report and the failure reason.
5. Fix with `add_revision(song_id, files, note)`: a new uncleared revision, re-render. Do not retry an unchanged
   failing render: autorender never retries a failed render either.
6. Notes: `save_dj_note(session, text)` for what you did and why; `post_activity(text)` for one-line feed updates.
7. Air: the operator clears a revision. Then `queue_song(song_id, revision, position="next"|"end")`, or
   `save_lineup` + `queue_lineup` for crossfaded sets (uncleared entries are skipped and reported). Queue
   control is `get_station` and `remove_from_queue`. Queueing is not clearing, and the DJ never clears or
   empties the station's queue on its own initiative.
   Cleanup: `delete_song` / `delete_revision` soft-delete test or unplayable songs and superseded failing revisions
   (hidden from Library, rotation and renders; an operator can restore a song). They refuse queued or on-air items, a
   song's last revision, and cleared items unless `force=true`, which is only for an exact deletion the operator asked for.
8. Reusable code: `create_tool` / `add_tool_revision` store a Python program; a mashup is `create_song(engine="tool",
   tool={id, revision}, inputs=[...])` over CLEARED input revisions; a generator tool needs no `inputs`.

## Engines and when to use each
| Engine | Files | Reach for it when |
|---|---|---|
| python | `song.py` (`--out raw.wav --soundfont sf2 --seed N`) | most songs: numpy, pretty_midi + FluidSynth (GeneralUser GS), Pedalboard effects, Surge XT and Dexed plugins |
| csound | one `.csd` | precise synthesis, FM and subtractive voices, score generation |
| strudel | one `.js` pattern; params `seconds` (default 180), `cps` | live-coding style patterns, quick drum/bass grooves |
| scsynth | `song.py` writing an OSC score (`--out score.osc --seed N`, supriya) | SuperCollider SynthDefs, buses and groups |
| sonicpi | one `song.rb` in the Sonic Pi dialect (`live_loop`, `play`, `sample`, `with_fx`); params `seconds` (default 180) | Sonic Pi sounds and its CC0 samples; a documented subset, an unknown word fails the render with its line (`cookbook/sonicpi`) |
| tool | `tool={id, revision}` + optional `inputs` | mixes and mashups over cleared songs, or an original song from a generator tool (no inputs) |

Engines run offline in a sandbox: no audio device, no network. Cookbooks and tested snippets are in
`get_music_reference()`. Any length from 1 to 5 minutes (60-300 s) is valid and the target is 3 minutes (about 180 s), with a planned section
arrangement; shorter or longer only when the piece calls for it, never below 60 s or above 300 s.

Engine skills (one per engine, load the one you use): `aw-dj-python`, `aw-dj-csound`, `aw-dj-strudel`, `aw-dj-scsynth`,
`aw-dj-sonicpi`, `aw-dj-tool`.

## Working rules from the retro
These come from measured mistakes (sources: DJ notes, render failure reasons, the cleanup audit and the Sonic Pi runs).
- Load the engine skill before writing. Most repeated failures (a silent Sonic Pi render, Symbol plus Integer, float64 memory
  blow-ups, silent tails) are written down there with the fix.
- One song is a few revisions. A fix is `add_revision` on the same song, never a new song with a `-v2` slug, and never a new
  revision per guess: read the exact failure reason, change the one thing it names, bisect when it does not name one
  (mute one loop or stem at a time). One Sonic Pi song took 19 revisions; three others 4 to 8 chasing a silent render.
- Do not leave probe or test songs. If you must probe the sandbox, make one named probe, say so in the note, and
  `delete_song` it yourself when done. Auto-clear can mark a probe cleared, and then you cannot delete it without `force`
  (two `aw-scratch-probe-*` songs are stuck this way), so prefer a short diagnostic revision of your own song to a probe song,
  and delete that revision with `delete_revision` (the audit found 21 probe songs and 21 superseded failing revisions). Also
  `delete_revision` your own superseded failing revisions of a song you keep.
- Verify before you report: after `wait_render`, read `get_render` and quote state, loudness, peak and duration. "Render ok"
  without the numbers is not a report (several runs said they had not seen the loudness or peak). A song with a failed render
  is not done; if you cannot fix it, say so with the reason.
- Never queue, clear, or empty the queue unless the operator asked in this request. Say a new song is uncleared and the
  operator clears it in Library. If `get_song` shows a revision cleared that you did not clear, that is auto-clear: report
  it, do not touch it.
- Slugs and titles are original: no artist or track names. Five songs carry one in the slug (`daftpunk-`, `guetta-`,
  `walker-`, `tiesto-`, `alok-`). A style brief may name an artist; the slug and title may not. Do not put an `aw-` prefix
  or the word "Aw" in a title.
- Stderr is not returned to you; only the failure reason is. Put debug text in the reason with `raise SystemExit(text)` once,
  and do not leave that code in a kept revision.
- No operator request id in the dispatch means no `update_request`.
- Report briefly: slug, revision, render state with LUFS/peak/duration, cleared or not, one line on the music.

## The plugin helper dj_synth.py (Surge XT, Dexed and sampled real instruments)
Python songs get real instruments through the installed helper (source: `dj/dj_synth.py` in the app repo):

```python
from dj_synth import instrument
bass = instrument("Surge XT", recipe="bass")             # parameter recipe: bass, pluck, string_pad, brass_lead, soft_keys
keys = instrument("Dexed", program=5)                    # Dexed voice 0-31
lead = instrument("Surge XT", "Leads/Sine Lead")         # one of 15 Surge factory patches
tweak = instrument("Surge XT", recipe="pluck", params={"a_filter_1_cutoff": 1200})
stem = bass(events, duration=2.0, sample_rate=44100).T   # events: (midi_bytes, seconds), with note-offs
```

## Sampled real instruments
For something that should sound like a real instrument, use a sampled one. Same call shape, same events:

```python
from dj_synth import instrument, DRUMS
piano = instrument("Grand Piano")
kit = instrument("Drum Kit")                         # play DRUMS["kick"], DRUMS["snare"], DRUMS["hat_closed"], ...
stem = piano(events, duration=8.0, sample_rate=44100)  # float32, shape (2, n): same as the plugins, no extra transpose rules
```

Names (exact, case-insensitive): Grand Piano, Upright Piano, Nylon Guitar, Steel Guitar, Electric Guitar Clean, Electric Guitar Jazz, Electric Bass, Tenor Sax, Clarinet, Drum Kit, Violin, Viola, Cello, Contrabass, Strings, Pizzicato Strings, Trumpet, Trombone, French Horn, Brass Section, Alto Sax, Flute, Oboe, Bassoon, Upright Bass.
Details that matter:
- `Drum Kit` is a rock kit: MIDI 48 kick, 50 snare, 52 closed hat, 53 open hat, 54 ride, 58 crash, 61-64 toms (see `DRUMS`).
- Playable ranges: Electric Bass MIDI 26-45, Tenor Sax 43-89, Clarinet 45-91, Steel Guitar 39-85, electric guitars 35-86,
  Nylon Guitar 29-88. A note outside the range is silent, not an error.
- Honoured MIDI: note on/off, CC1 (modulation), CC7 (volume), CC11 (expression), CC64 (sustain pedal), pitch bend.
  Anything else (program change, aftertouch, other CCs) raises `ValueError`. Reverb and chorus are off: add your own.
- Do not pass `preset`, `program`, `recipe` or `params` to a sampled name (`ValueError`). An unknown name raises and
  lists every valid name.
- One call loads one bank and frees it; three banks in a row peak below 450 MB. Render each instrument to its own
  stem, mix, then `del` it, exactly as for plugins.
- Still synthetic or weak: strummed chords (no strum samples: stagger the notes by 10-30 ms yourself), fast repeated
  drum hits (no round-robin: the same sample repeats), exposed slow solo strings and brass (best inside a section
  or under other parts), distorted guitar (there is no distortion bank; use Pedalboard `Distortion`).

## The plugin helper, details
One instance is one sound; load a second instance for a second voice. Anything outside the lists above (an unknown
patch, recipe or program, or a Dexed program outside 0-31) raises `ValueError`: treat it as the limit, not a bug to
patch around inside a song. The authoritative lists, Dexed program names and measured brightness/loudness are in
`get_music_reference("cookbook/python", section="synths")`; audition a voice with a one-note render before building a
song on it. Do not copy the helper's code here or into a song.

Rule: do not reuse the same presets across songs. Check the previous songs' notes and pick a different voice, patch
or program for the lead, pad and bass than the last few songs used, and say in the note what you chose.

## Render checks (all must pass)
- Duration 60-300 s (1-5 min, target 3 min), not silent: every 2 s window above -60 dBFS RMS (the first 0.5 s and the last 2 s may be quiet).
- Integrated loudness -16 LUFS +/- 1 LU. The render worker adjusts gain to the target, so the mix is judged after
  that gain change.
- Zero clipped samples and sample peak at or below -1 dBFS (the hard check). Aim for a peak below -3 dBFS. Keep the
  peak under about 13 dB above the integrated loudness before the gain change (a -20 LUFS mix needs a peak under
  -7 dBFS); compress or limit transients and remeasure.

## Sandbox limits
Wall time 1100 s, CPU 1200 s, memory 1024 MB (resident memory of the whole process tree), output 256 MB, 64
processes, no network. Plugins and long songs are where it bites.
- Use float32 buffers (`np.float32`), never float64 stereo arrays of a whole song at several stems.
- Mix stems into the song buffer one at a time and `del` each stem before the next. Do not hold all stems at once.
- Render long songs in sections, not one giant array. Load each plugin instance only while you need it.

## Failures seen and what to do
- `memory limit 1024 MB`: too many full-length float64 stems or plugin instances alive at once. Go float32, mix and
  release stems one by one, shorten reverb tails you keep as arrays.
- Silent tail or silent windows: an arrangement section with no notes, a note-off with no room for the tail, or a
  plugin that only starts after its first audio block. Give plugin renders `duration` that covers the last note plus
  its release, and make every section play something.
- Dead loops: a `while` that waits on a condition never reached (scheduler, note stream, `wait_render` followed by
  an unchanged retry). The 1100 s wall limit kills it. Bound every loop by bars or seconds.
- Peak or clipping failures: stacked stems summed over full scale. Lower stems or limit before the final gain.
- Wrong loudness: very dense or very sparse mixes. Remeasure from the report and adjust balance, not just gain.
- Uncleared song queued: `not_cleared`. Report it, do not work around it.

## Songs from a recording (audio to draft song)

Tools: `submit_audio_analysis(file, title, licence, licence_note)`, `get_audio_analysis(analysis_id, wait_s, detail)`, `list_audio_analyses()`. The file is a WAV or MP3 of 60 s to 10 min and at most 64 MB, already in the station inbox (`/data/reverse/inbox/` or `PUT /api/apps/dj/reverse/inbox/<name>`); MCP never carries audio bytes. The analysis runs in the sandbox with no network; the result is a normal Python-engine song (revision 1, provenance kind `adapted`) with `analysis.json` beside `song.py`, rendered automatically.

What you get: tempo, key, section bars, a chord root per bar, a bass root per beat, a 16-step drum pattern and a rough melody that is low confidence. A constant 4/4 grid is assumed and a half or double tempo can be read on some tracks (check `summary.bpm`); the melody is not note for note (measured F1 about 0.3 on clean renders).

Rules: the song carries a permanent re-creation marker. It is never auto-cleared, a person's Clear works only if a licence was stated at submission, and its code cannot be copied into another song (refused). State a licence only when the operator did.

## Originality
Everything is your own composition (provenance original, CC0-1.0) unless the operator supplied the material and its
licence. The references teach technique; never copy a melody, lyric, sample or riff, and never name an artist or
track in a title or note.
