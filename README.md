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
