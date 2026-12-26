# aw-app-dj

DJ app for aw-workspace: a Tier-2 container app (`id: dj`).

This release is the engine image: one image with five offline music engines and
five seed songs. No mixer, DJ agent or streaming yet.

- **Engines**: Csound, Python (pretty_midi + FluidSynth + Pedalboard), Strudel
  (Node, no browser), scsynth (supriya SynthDefs + an OSC score), Sonic Pi (a Ruby harness for a documented subset of the Sonic Pi
  language: virtual time, Sonic Pi's own compiled synth defs and CC0 samples, rendered by the same offline scsynth
  stage; see `knowledge/cookbook/sonicpi.md`). No audio
  device, no network, no host packages.
- **Render contract** (`dj/render.py`): `python -m dj.render <song_dir> <out_dir>`
  writes `<id>.wav` (44.1 kHz stereo 16-bit) and `<id>.render.json`; exit 0 on
  pass, 1 on engine error or failed check. Each engine is its own child process
  with a fixed minimal environment.
- **Songs** (`songs/<id>/song.json` + source): Neon Rain (Csound, the reference)
  and four originals: Dotted Lanterns (Python), Glass Tide (Strudel), Copper
  Wire (scsynth), Amber Static (Sonic Pi). All 96 BPM, A minor, uncleared (clearance lives in the library, not the song).
- **DJ default length** (`prompts/dj.md`): songs the DJ writes may be 1-5 minutes (60-300 s) with a 3 minute target (about 180 s; the scorecard adds
  up to 5 points near it) with a planned section arrangement and variety from recent songs; shorter only on request. The seed
  songs stay at 60 s (Glass Tide pins `seconds: 60`); a new Strudel or Sonic Pi song created without a `seconds` param is stored with
  `seconds: 180` (existing revisions keep the 60 s render fallback).
- **Checks** (`dj/checks.py`): 60-300 s (one to five minutes, target three), not silent, zero clipped samples, peak at
  or below -1 dBFS, integrated loudness -16 LUFS +/- 1 LU for every track.
- **Image**: `docker build -f container/Dockerfile .` (context = repo root). The
  last build stage renders every song with the network disabled and runs the
  checks, so an image whose engines cannot render offline does not build.
- **First boot**: the service answers `/healthz` at once and renders the seed set
  into `/data` (`$AW_APP_DATA`) in the background; the engine report is served at
  `/api/apps/dj/engines/check` (guarded, declared in `contributes.doctor`). A
  failed render leaves the baked master playable.
- **Release**: manual only (`workflow_dispatch` on `release.yml`), one dispatch per release: build from the repository
  root with the commit SHA baked in, push `ghcr.io/fredericowu/aw-app-dj:latest` and `:<sha>`, bump and tag through the
  shared marketplace workflow, then add `:v<version>` to the same image (same digest, no rebuild). The installed app is
  workspace-authenticated: no `routes:public`, no public paths. The one exception is `/now-playing` (`routes:local`, `local_paths`): readable without identity from core loopback only, for the Office rooftop DJ label. Never re-run a failed Release job (the bump has no
  "already released" guard).
- Licence: GPL-3.0-or-later (`LICENSE`); `strudel-harness/` is AGPL-3.0. See
  `NOTICE` and `assets/ledger.json`.
- Tests: `python -m pytest tests` (needs numpy, soundfile, pyloudnorm);
  `python3 tests/validate_manifest.py aw-app.json`.

## Sandboxed rendering (Agents FM 04)

Every engine child process runs inside bubblewrap (`dj/sandbox.py`): new user, mount, PID, network, IPC
and UTS namespaces, no `/proc`, no `/data`, an empty environment, a read-only root with only `/usr`, `/etc`,
`/opt/venv`, the assets and the Strudel and Sonic Pi harnesses bound in, and one writable directory, the render scratch.
The song is copied into the scratch first, so an engine never sees the library. Limits: 1100 s wall time,
1200 s CPU, 1 GB memory for the process tree (watchdog), 256 MB of output, 64 processes. A boot self-test
(`GET /sandbox/check`, the "DJ sandbox" doctor entry) runs hostile canaries through the same path; if it
fails, only the image's seed songs may render (unsandboxed, as before) and everything else is refused with
`sandbox unavailable`. `DJ_SANDBOX=off` exists for unit tests only.

- `dj/renderjobs.py`: one sequential low-priority worker; a failed job keeps its reason and the limit hit; a
  job running at restart is marked failed. A (song, revision) with a queued or running job is never queued twice.
  The wall limit leaves room for a 300 s track: the slowest engine measured (Python, pretty_midi + FluidSynth +
  Pedalboard) took 110.7 s for a 64 s song, about 1.7x real time, so a 300 s track needs about 520 s of the 1100 s wall (a 2x margin).
- Autorender (app setting `autorender`, env `DJ_AUTORENDER`, default on): every song or revision the DJ writes
  (`create_song`, including tool songs, and `add_revision`) is queued as `requested_by: auto` right after the write.
  On start, the current revision of every live song with no render is queued as `auto:backfill`, at most 10 per
  boot; the rest are listed in the log and the activity feed and picked up on the next boot. Skipped: a revision
  with a queued/running job, a valid cached render for this toolchain, a failed job (a failure stays failed with
  its reason until someone presses Retry), a tool song whose pinned tool or inputs are missing, and archived or
  soft-deleted songs. A new tool revision renders nothing by itself (a tool has no audio); the tool song that pins
  it does. The Library shows each revision as queued, rendering, rendered (checks passed) or failed (reason).
- Music tools (`library/tools/<id>/revisions/<NNNN>/tool.py`): sandboxed Python programs, run only as the
  render of a song with `engine: "tool"` that pins the tool revision and its cleared inputs by hash.
- `python -m dj.sandbox --hostile` (hostile fixtures), `python -m dj.sandboxdrill` (the image drill) and
  `--failclosed` run in the image job of `.github/workflows/test.yml`.

## Music reference library (`knowledge/`)

What the DJ agent reads before it writes a song. The agent has no files, web or knowledge base, so the tree ships in
the image (`/app/knowledge`) and is read only through the DJ tool `get_music_reference(topic, section)`
(`dj/knowledge.py`; topics are a strict slug path, nothing outside the tree can be named).

- `INDEX.md`: the originality rule, how to use the library, and every topic. `get_music_reference()` returns it.
- `styles/<style>.md`: deep-house, melodic-house, nu-disco, dark-techno-pop, afro-house, boom-bap, trap, lofi-hip-hop,
  g-funk, ambient, chillout. Fixed sections (Tempo and swing, Keys and modes, Drums with 16-step grids, Bass, Harmony,
  Lead and hook, Pads and texture, FX and transitions, Arrangement, Mix notes, Common mistakes, Engine notes, Sources
  with the URLs that were opened and the date checked).
- `references/<style>.md`: tracks to study (what to listen for) and reading; `references/general.md`: theory, drum
  patterns, progressions, sound design, mixing and loudness. For learning technique only: songs stay original.
- `cookbook/<engine>.md` (strudel, python, csound, scsynth, sonicpi): engine contract, recipes per topic (drums, bass, keys,
  leads, textures, fx, mix) and gotchas. Each topic points at `snippets/<engine>/<topic>.<ext>`, a complete program.
- The prompt (`prompts/dj.md`) makes it an always-on step: pick the style, load its note and the engine cookbook,
  write the beat spec (BPM, swing, key, grid, bass, progression, bars per section) before the code.
- Checks: `tests/test_knowledge.py` (sections, grids, index lists every file, links well-formed, cookbook snippets
  exist, files under 300 lines, the tool and its path guard). The CI image job renders every snippet through the real
  engines with `tools/render_snippets.py` (audio finite, not silent in any second). Locally, with the image:
  `docker run --rm -i --network none -e DJ_SANDBOX=off ghcr.io/fredericowu/aw-app-dj:latest python - < tools/render_snippets.py`
  checks the image's own copy; to check a working tree, pipe it in with tar and pass the directory as the first argument.
- Adding a style: add `styles/<slug>.md` and `references/<slug>.md` with the same sections, list both in `INDEX.md`,
  and add the slug to `STYLES` in the test.

## Rights, notices and source (Agents FM 07)

- `assets/ledger.json`: every third-party component with version, source, licence and status; `assets/packages.json`:
  every dpkg, pip and npm package in the image. CI fails when the image holds a package without a row
  (`tools/ledger_emit.py` + `tools/ledger_check.py`). `NOTICE` carries the licensing summary.
- Cleared for the private, workspace-authenticated station only. Broadcast rights for public rotation, and Frederico's
  audition of the original POC mix, are a later milestone. The five seeds are verified by measurement, not by ears.
- Source obligations: this public repository at the released tag holds everything needed to rebuild the image
  (`docker build -f container/Dockerfile .`); the UI footer links it; `strudel-harness/` carries its AGPL text.
- The image starts and plays with `--network none` (CI runs first boot and the seed set that way).

## Security: clearance and auto-clear

Nothing airs until a revision is cleared. A clear is an operator's click in Library (`POST
/library/songs/<id>/revisions/<n>/clear`): it needs the identity the edge proxy sets from a signed-in session,
refuses an API key, and needs a passing cached render. Every clear and revoke is appended to
`songs/<id>/clearance.jsonl` with who, when and the source hash. The DJ agent and its MCP tools cannot clear,
revoke, or read or change the auto-clear switch.

**Auto-clear** (`dj/autoclear.py`) is an optional operator switch in Library, **off by default**. The risk: when it
is on, a song an agent wrote can go on air without anyone hearing it first, so an agent could publish something
unwanted (an infringing melody the rules cannot detect, an offensive title the denylist misses). Turn it on only if
you accept that, and audit the Library.

- The switch is not an app setting, env var or tool: it is `library/auto-clear.jsonl` (append-only, who/when/note
  per change, absent = off), written only by `POST /library/auto-clear` behind the same signed-in-person check as
  Clear. Reading it (`GET /library/auto-clear`) needs that person too. Turning it on in the UI takes two clicks.
- Scope: `dj` (default) only revisions written by the DJ agent (author `agent:$DJ_AGENT_SLUG`); `all` any author.
- When on, after each render job a revision is auto-cleared only when **all** of these hold:
  1. the job finished and a valid cached render exists for the current source under the **current toolchain
     fingerprint** (which hashes `dj/checks.py`, so a render from before the checks changed never counts), and its
     report re-passes duration 60-300 s, loudness -16 +/- 1 LUFS and peak <= -1 dBFS;
  2. the song is not deleted, it is not already cleared, and it was never revoked under the current fingerprint (a revoke records the
     fingerprint; a revoke from before this feature blocks auto-clear for good);
  3. it is in scope;
  4. engine `python`, `csound`, `strudel`, `scsynth` or `sonicpi`: provenance kind `original` or a CC0 `licence` that the
     author actually stated (`provenance.declared`, recorded by the DJ tools; a default is not a declaration), no
     `source_url`, and no known copyrighted title or artist (`KNOWN_WORKS`, whole words) in the title or metadata;
     engine `tool` (mixes, mashups): every pinned input revision is cleared right now. Any other engine: never.
- Anything else stays pending; Library shows "needs manual clear" with the reason, and a pending count.
- The clear is logged in the same `clearance.jsonl` with `by: "auto-clear"`, the `rule`, `render_job_id`,
  `render_sha256` and `fingerprint`, and shows an "auto-cleared" badge. Revoke works exactly as for a person's clear.
- Turning it on does not sweep existing renders: it applies to render jobs that finish afterwards.

## Capabilities and the entrypoint

The core adds `CAP_CHOWN` to every container; podman makes it an ambient capability for a non-root user, and
bubblewrap refuses to start while any capability is held. The image `ENTRYPOINT` is
`setpriv --inh-caps=-all --ambient-caps=-all --`, so PID 1 holds none. `docker exec` does not pass through the
entrypoint: ask `GET /sandbox/check`, or prefix exec'd checks with the same wrapper. The app can never chown inside
its container.

## Deleting songs (soft delete) and retention

- **Delete** is an operator action: the Delete button in a song's detail in Library (two clicks, the second one
  within 4 s, no modal), or `POST /api/apps/dj/library/songs/<id>/delete` with a signed-in session. An API key is
  refused (403), like clearance. It deletes the **whole song**, every revision: revisions are an immutable
  history of one song, and "stop this revision from airing" is already a revoke.
- **Soft**: `library/songs/<id>/meta.json` gets `deleted_at`, `deleted_by` and a `deletion_log` entry (mirrored with
  the library); station.db migration 5 indexes the two fields. No revision, render or `clearance.jsonl` line is
  touched: the clearance log stays append-only and the song keeps its history.
- **Hidden everywhere**: Library list and search, the queue pickers, MCP `list_songs` / `get_song` (both take
  `include_deleted=true` to see them), `render`, rotation (a deleted song is never cleared for air), `queue_song`
  and saved lineups (entry skipped with `error: deleted`), `save_lineup` and new tool songs (refused).
- **Queue protection**: delete is refused with 409 and the reason while the song is queued ("remove it from the
  queue first"), locked as next, or on air. Nothing is pulled off the queue or off air behind the operator's back.
  A queued row that slips past this (a race) is dropped at the commit point with "song deleted before it aired".
- **Mashups**: an existing tool song whose input was deleted keeps rendering and airing (its pins and files are
  intact). A new tool song cannot use a deleted input.
- **Restore**: Library > Deleted songs > Restore, `POST .../library/songs/<id>/restore`, or
  `docker exec aw-app-dj python -m dj.trash restore <id> --by <name>`. The song comes back exactly as it was,
  clearance included.
- **Retention policy**: a deleted song is kept for at least **365 days**. Nothing purges automatically. A purge is a
  manual, dry-run-by-default command:

  ```bash
  docker exec aw-app-dj python -m dj.trash list                          # deleted songs, oldest first
  docker exec aw-app-dj python -m dj.trash purge                         # dry run: due (>= 365 days) and blocked
  docker exec aw-app-dj python -m dj.trash purge --older-than-days 400   # a different threshold, still a dry run
  docker exec aw-app-dj python -m dj.trash purge --apply                 # really remove the due ones
  ```

  `--apply` removes `songs/<id>` from the library (the mirror's git history keeps it) and the song's cached renders.
  A song still pinned as an input by a tool song that is not being purged in the same run is reported as
  `blocked` with `blocked_by` and is never removed.

## Operator panel (`/api/apps/dj/panel/`)

Favicon (a five-bar waveform, amber on dark): `/api/apps/dj/favicon.ico`, `favicon.svg`, `favicon-32.png` and
`apple-touch-icon.png`, linked mount-relative from the panel and `#onairview` pages.

`GET /api/apps/dj/` (the app root) answers 301 with a relative `Location: panel/`, so the mount prefix is kept.

Layout from the approved UX-Proto `agents-fm-operator-panel` (card 4345bf3b); plain HTML/CSS/JS in `container/ui/`, no
build step, every action uses the same endpoints as before.

- Header: brand, On Air / Library / DJ tabs (the active one highlighted), station state and the title on air, and
  "Full view" to `#onairview`. Tabs are the URL hash (`#onair`, `#library`, `#dj`); `#onairview` still redirects.
- Library: auto-clear bar (operator-only, hidden for API keys) with an expandable "What does this do?" explainer;
  a song list with one aligned row per revision (title, engine, clearance and render status, length) and search,
  engine, clearance, render-status and sort filters; a detail pane with Overview, Preview, Clearance, Revisions and
  Source sections. "Clear r1" is the button label and the source hash is shown apart. Revoke, Delete (in a Danger
  zone) and turning auto-clear on ask first in an in-page dialog (never `window.confirm`: the panel is an iframe).
  Deleted songs and Music tools sit below. On a phone the list and the detail are separate screens with a Back button.
- On Air and DJ: Listen, the queue (Play next, Add to end, Remove), activity, Ask the DJ, requests (an inline
  "Play result" player for a rendered result, Open in Library, Render result), chat and DJ notes.
- DJ tab, operator actions (a signed-in person; an API key gets 403, the DJ agent has no tool for them):
  - Queue order: ↑/↓ on each queued item, `POST /queue/<id>/move {to}` (position among the queued items; a locked
    item cannot move). Play next, Add to end and Remove are unchanged.
  - Rotation: the revisions the station falls back to when the queue is empty, and "Take out" per song (asks first).
    `POST /station/rotation {song_id, include, note}` sets `rotation: false|true` in the song's `meta.json` with a
    `rotation_log` trail; `GET /station/rotation` lists the rotation and the songs taken out. Clearance is not touched:
    a song out of rotation stays cleared and can still be queued by hand. "Put back" restores it.
  - Lineups: pick a saved lineup and "Queue lineup" (asks first; only its cleared entries are queued,
    `POST /queue/lineup`, now operator-only), or name the current queue and "Save queue as lineup"
    (`POST /lineups {slug, name, entries}`, replacing a lineup of the same name asks first). `GET /lineups` lists them.
    The DJ tools `queue_lineup` and `save_lineup` are unchanged.
- Library detail: Preview shows the render's peak level (dBFS) next to duration and loudness, and Overview shows whether
  the song is in rotation.
- Not built from the prototype: manual ordering of the rotation and "Load lineup into rotation" (the station picks the
  fallback order itself to keep variety, see the rotation notes), and "Add selected revision" to the rotation (clearing a
  revision is what puts it in rotation).

## #onairview: the broadcast view

A read-only, full-screen page of the station made to be captured and streamed: station name and ON AIR, now playing
(title, engine, bpm, key, mood, progress, countdown ring to the next track), and a right-hand bar with up next (5),
the requests panel and recently played (5, full titles, wrapping), over audio-reactive waves (bars plus an
oscilloscope line, tinted by the song) and a beat-synced background. A track change slides the title in with a glitch and sweeps a NOW PLAYING banner; the 8 s crossfade
pulses; queue and request rows slide in and out; a new request pops a NEW REQUEST toast. It has no station controls.
The only button is the audio button in the bottom-right corner. While audio is playing it is a local mute/unmute,
fully transparent unless the pointer is over the page (also shown on keyboard focus, and for 3 s after a tap on a
touch screen), so it never appears in a capture. While audio is not playing it is shown as a visible "audio off"
(muted speaker) button.

- Page: `/api/apps/dj/onair/` on the workspace API host (`#onairview` in the operator window redirects there).
- Data: `GET /api/apps/dj/onair/state`, polled every 2.5 s, backing off to 20 s on failure. A failed poll keeps the
  last state on screen with a quiet "tuning..." tag; errors are never shown. `dj/onair.py` builds the body field by
  field (an allow-list): titles, engine names, bpm/key/mood and times only. Never song ids, queue or request ids,
  identities (requesters show as Studio, DJ or Rotation), clearance, uncleared or deleted songs, failed or dropped
  queue items, render failures, request errors, DJ replies or chat. Request text is one line, at most 80
  characters, with links, e-mails, paths and token-like strings hidden and obvious profanity masked.
- Audio: on by default. The page tries to play on load. Browsers usually block autoplay with sound; then the
  "audio off" button is shown, and clicking it starts the sound. Clicks anywhere else on the page do not start
  audio. Once audio plays the button goes back to hover/focus/tap-only and works as mute/unmute. In a player that
  allows autoplay (the OBS browser source) use `?autoplay=1`: it plays on load and never shows the button unless
  hovered. `?audio=0` starts muted.
- Navigation: the operator panel has a "Full view" button at the right of its header that opens this
  page in the same tab (`#onairview` still redirects here too). On this page a matching button, left of the audio
  button, opens the operator panel. Like the audio button it shows only on hover, keyboard focus or for 3 s after a
  tap, and `?chrome=0` removes it.
- Waves: the page plays the station's own HLS stream into a Web Audio analyser. If autoplay is blocked or the stream
  is unreachable, the waves are synthesized from the track's bpm, so the screen never looks dead. The title follows
  the stream's program date while the stream plays (so it matches what is heard, about 15 s behind the station
  clock), the station clock otherwise.
- Access: the same exposure as the stream itself. `/live.m3u8` and `/segment` are behind the workspace guard (this app
  declares no `routes:public`), so the view is too: it needs a signed-in workspace session, and nothing about it is
  public. A tokened public URL was not added because public paths would also have to expose the stream, and the
  music is cleared for the private, workspace-authenticated station only (see Rights above).

### Streaming to YouTube with OBS

1. In OBS add a **Browser** source: URL `https://<workspace API host>/api/apps/dj/onair/?chrome=0&autoplay=1`,
   width 1920, height 1080, FPS 30, tick **Control audio via OBS** (OBS then captures the page audio).
2. The source needs the workspace session: right-click the source, **Interact**, and sign in once. The OBS browser
   keeps the cookie.
3. Settings > Output: video 1920x1080 at 30 fps. Settings > Stream: service YouTube - RTMPS, paste the stream key
   from YouTube Studio, then **Start Streaming**. (Pushing RTMP from the app itself is not part of this view.)

URL parameters:

| Parameter | Effect |
|---|---|
| `?audio=0` | Start muted (for an OBS setup that captures the audio separately); the stream still drives the waves. Default: audio on (`?audio=1` is accepted and means the same). |
| `?autoplay=1` | For players that allow autoplay (OBS browser source): play on load and never force the "audio off" button on screen. Without it, a blocked autoplay shows the "audio off" button, and only clicking it starts the sound. |
| `?stream=0` | Never open the stream; waves synthesized from the bpm. |
| `?chrome=0` | No cursor, no scrollbars. |
| `?bg=transparent` | Transparent page background, for an OBS overlay over other video. |
| `?calm=1` | Less motion (also on when the OS asks for reduced motion). |
| `?fps=30` / `?fps=60` | Animation frame cap, 10 to 60 (default 30). |

The layout is a fixed 1920x1080 stage scaled to the window, so 1280x720 is the same picture; a portrait window gets
a 1080x1920 layout.

## Audio to draft song (card 4415bf3b, slice 1)

`submit_audio_analysis` / `get_audio_analysis` / `list_audio_analyses` (MCP, profile `dj`) turn an operator-supplied WAV or MP3 (60 s to 10 min, 64 MB) into a draft Python-engine song. The file goes in `/data/reverse/inbox/` (host: `.aw-workspace/data/dj/reverse/inbox/`) or is uploaded with `PUT /api/apps/dj/reverse/inbox/<name>` (chunked write, 413 over 64 MB); the job moves it to `/data/reverse/jobs/<id>/`, outside the library, and it is never mirrored. The analysis (`dj/reverse/analyse.py`) is a child process in the bubblewrap sandbox (no network, no `/data`), fail-closed like a render; one heavy-work lock (`dj/heavy.py`) is shared with the render worker. `dj/reverse/codegen.py` turns the analysis into `song.py` deterministically (no LLM, no audio from the source). Table `reverse_jobs` is migration 6.

Gate: the song has `meta.json` `reverse` (set only here). `Library.clear` refuses it without a licence stated at submission (the route answers 409 `reverse_no_licence`), auto-clear never takes it, the DJ cannot copy its code into another song (`aw-dj-reverse-sketch` tripwire), and provenance is kind `adapted`. No ML dependency: the POC (`reports/reverse-poc.json`, `dj/reverse/poc.py`) measured basic-pitch and demucs and neither earns its weight, so the melody is a low-confidence DSP pitch track. CI runs `python -m dj.reverse.drill` beside the sandbox drill.

Limits: constant 4/4 grid, one tempo (a half/double tempo can be read), no vocals or lyrics, scores measured on clean soundfont renders (an upper bound), the song is cut at 280 s.

## Known limits

The contributed agent hardcodes workspace slug `aw`; a DJ turn is about 80k prompt tokens (mostly cache reads);
the app has no spend stop of its own (revoke the scoped key); `image_digest` inside `renders.json` stays null (the
app cannot learn its own digest; the digest-to-fingerprint mapping is in the release record). `save_dj_note` appends
a dated entry per call instead of replacing the earlier note.

## Offline VST3 instruments (Linux x86-64)

The image downloads and verifies these archives at build time in `container/install-synths.sh`.
Only the instruments, 15 Surge factory patches (copied from the same checksum-pinned package, so no new download) and GPL notices are installed (about 40 MiB). Dexed carries its own 32-voice cartridge.
Pedalboard 0.9.26 hosts both instruments. The build downloads about 223 MiB of archives and removes them in the same layer.
The existing GeneralUser GS bank already covers electric pianos and pads at zero extra cost. No new sample bank is required.
Ubuntu also supplies TimGM6mb (5.7 MiB, GPL-2, see /usr/share/doc/timgm6mb-soundfont/copyright). This revision uses neither bank for its synth parts.
See `knowledge/cookbook/python.md` under **synths** for the isolated Python API.

| Instrument | Licence and corresponding source | Archive SHA-256 |
| --- | --- | --- |
| [Surge XT 1.3.4](https://github.com/surge-synthesizer/releases-xt/releases/tag/1.3.4) | [GPLv3](https://github.com/surge-synthesizer/surge/tree/release_xt_1.3.4), /usr/share/doc/surge-xt/copyright | `a6e55064487f624147d515b9ae5fc79a568b69746675b2083abde628ca7bb151` |
| [Dexed 1.1.1](https://github.com/asb2m10/dexed/releases/tag/v1.1.1) | [GPLv3](https://github.com/asb2m10/dexed/releases/download/v1.1.1/dexed-source-c314161.tar.gz), /usr/share/doc/dexed/copyright | `54127bb66a88e5dff23001d2c4141b47da233f71290b02be070e3f7326cb7ba6` |

## Sampled real instruments

`container/install-instruments.sh` (its own build stage, so p7zip never reaches the image) downloads eleven
SoundFont banks, verifies every archive's SHA-256 and installs them under `/usr/share/dj-instruments` (about 0.5 GB
unpacked; `/usr` is bound into every sandbox). `dj_synth.instrument("Grand Piano")` returns a callable with the plugin
call shape and renders through the image's FluidSynth, one bank in memory at a time. 25 names: Grand Piano, Upright
Piano, Nylon Guitar, Steel Guitar, Electric Guitar Clean, Electric Guitar Jazz, Electric Bass, Tenor Sax, Clarinet,
Drum Kit, Violin, Viola, Cello, Contrabass, Strings, Pizzicato Strings, Trumpet, Trombone, French Horn, Brass Section,
Alto Sax, Flute, Oboe, Bassoon, Upright Bass. Licences, URLs and checksums: `assets/ledger.json`; credits: `NOTICE`.
The sound is sampled, not synthesised, but it is still a sound bank: see the cookbook for what stays synthetic.

Vital Basic is excluded. Its [EULA](https://vital.audio/eula) does not grant blanket redistribution of the
download and the [source licence notes](https://github.com/mtytel/vital#what-can-you-do-with-the-source)
explicitly exclude redistribution of the free presets. Fetching the package during a build would still
redistribute it in the resulting image.
