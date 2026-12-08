# aw-app-dj

DJ app for aw-workspace. This is the skeleton release: a Tier-2 container app
(`id: dj`) with a stub service exposing `/healthz` and `/api/apps/dj/public/ping`.
No mixer, DJ agent, engines or music yet.

- Licence: GPL-3.0-or-later (`LICENSE`); `strudel-harness/` is AGPL-3.0. See `NOTICE`.
- Image: `ghcr.io/fredericowu/aw-app-dj` built from `container/Dockerfile`.
- Validate the manifest: `python3 tests/validate_manifest.py aw-app.json`.
