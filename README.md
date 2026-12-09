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
- **Checks** (`dj/checks.py`): 55-65 s, not silent, zero clipped samples, peak at
  or below -1 dBFS, integrated loudness -16 LUFS +/- 1 LU for every track.
- **Image**: `docker build -f container/Dockerfile .` (context = repo root). The
  last build stage renders every song with the network disabled and runs the
  checks, so an image whose engines cannot render offline does not build.
- **First boot**: the service answers `/healthz` at once and renders the seed set
  into `/data` (`$AW_APP_DATA`) in the background; the engine report is served at
  `/api/apps/dj/engines/check` (guarded, declared in `contributes.doctor`). A
  failed render leaves the baked master playable.
- **Release**: nothing publishes this image yet. `release.yml` is
  `workflow_dispatch` only until card 07 (rights and audition).
- Licence: GPL-3.0-or-later (`LICENSE`); `strudel-harness/` is AGPL-3.0. See
  `NOTICE` and `assets/ledger.json`.
- Tests: `python -m pytest tests` (needs numpy, soundfile, pyloudnorm);
  `python3 tests/validate_manifest.py aw-app.json`.

## Sandboxed rendering (Agents FM 04)

Every engine child process runs inside bubblewrap (`dj/sandbox.py`): new user, mount, PID, network, IPC
and UTS namespaces, no `/proc`, no `/data`, an empty environment, a read-only root with only `/usr`, `/etc`,
`/opt/venv`, the assets and the Strudel harness bound in, and one writable directory, the render scratch.
The song is copied into the scratch first, so an engine never sees the library. Limits: 300 s wall time,
600 s CPU, 1 GB memory for the process tree (watchdog), 256 MB of output, 64 processes. A boot self-test
(`GET /sandbox/check`, the "DJ sandbox" doctor entry) runs hostile canaries through the same path; if it
fails, only the image's seed songs may render (unsandboxed, as before) and everything else is refused with
`sandbox unavailable`. `DJ_SANDBOX=off` exists for unit tests only.

- `dj/renderjobs.py`: one sequential low-priority worker; a failed job keeps its reason and the limit hit; a
  job running at restart is marked failed.
- Music tools (`library/tools/<id>/revisions/<NNNN>/tool.py`): sandboxed Python programs, run only as the
  render of a song with `engine: "tool"` that pins the tool revision and its cleared inputs by hash.
- `python -m dj.sandbox --hostile` (hostile fixtures), `python -m dj.sandboxdrill` (the image drill) and
  `--failclosed` run in the image job of `.github/workflows/test.yml`.
