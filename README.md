# aw-app-dj

DJ app for aw-workspace: a Tier-2 container app (`id: dj`).

This release is the engine image: one image with four offline music engines and
four seed songs. No mixer, DJ agent or streaming yet.

- **Engines**: Csound, Python (pretty_midi + FluidSynth + Pedalboard), Strudel
  (Node, no browser), scsynth (supriya SynthDefs + an OSC score). No audio
  device, no network, no host packages.
- **Render contract** (`dj/render.py`): `python -m dj.render <song_dir> <out_dir>`
  writes `<id>.wav` (44.1 kHz stereo 16-bit) and `<id>.render.json`; exit 0 on
  pass, 1 on engine error or failed check. Each engine is its own child process
  with a fixed minimal environment.
- **Songs** (`songs/<id>/song.json` + source): Neon Rain (Csound, the reference)
  and three originals: Dotted Lanterns (Python), Glass Tide (Strudel), Copper
  Wire (scsynth). All 96 BPM, A minor, uncleared (clearance lives in the library, not the song).
- **DJ default length** (`prompts/dj.md`): songs the DJ writes default to about three minutes (170-190 s, 150-200 s
  accepted) with a planned section arrangement and variety from recent songs; shorter only on request. The seed
  songs stay at 60 s (Glass Tide pins `seconds: 60`); a new Strudel song created without a `seconds` param is stored with
  `seconds: 180` (existing revisions keep the 60 s render fallback).
- **Checks** (`dj/checks.py`): 55-200 s (one to about three minutes), not silent, zero clipped samples, peak at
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
`/opt/venv`, the assets and the Strudel harness bound in, and one writable directory, the render scratch.
The song is copied into the scratch first, so an engine never sees the library. Limits: 720 s wall time,
900 s CPU, 1 GB memory for the process tree (watchdog), 256 MB of output, 64 processes. A boot self-test
(`GET /sandbox/check`, the "DJ sandbox" doctor entry) runs hostile canaries through the same path; if it
fails, only the image's seed songs may render (unsandboxed, as before) and everything else is refused with
`sandbox unavailable`. `DJ_SANDBOX=off` exists for unit tests only.

- `dj/renderjobs.py`: one sequential low-priority worker; a failed job keeps its reason and the limit hit; a
  job running at restart is marked failed. A (song, revision) with a queued or running job is never queued twice.
  The wall limit leaves room for a 200 s track: the slowest engine measured (Python, pretty_midi + FluidSynth +
  Pedalboard) took 110.7 s for a 64 s song, about 1.7x real time, so a 200 s track needs about 350 s.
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

## Rights, notices and source (Agents FM 07)

- `assets/ledger.json`: every third-party component with version, source, licence and status; `assets/packages.json`:
  every dpkg, pip and npm package in the image. CI fails when the image holds a package without a row
  (`tools/ledger_emit.py` + `tools/ledger_check.py`). `NOTICE` carries the licensing summary.
- Cleared for the private, workspace-authenticated station only. Broadcast rights for public rotation, and Frederico's
  audition of the original POC mix, are a later milestone. The four seeds are verified by measurement, not by ears.
- Source obligations: this public repository at the released tag holds everything needed to rebuild the image
  (`docker build -f container/Dockerfile .`); the UI footer links it; `strudel-harness/` carries its AGPL text.
- The image starts and plays with `--network none` (CI runs first boot and the seed set that way).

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

## Known limits

The contributed agent hardcodes workspace slug `aw`; a DJ turn is about 80k prompt tokens (mostly cache reads);
the app has no spend stop of its own (revoke the scoped key); `image_digest` inside `renders.json` stays null (the
app cannot learn its own digest; the digest-to-fingerprint mapping is in the release record). `save_dj_note` appends
a dated entry per call instead of replacing the earlier note.
