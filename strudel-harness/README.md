# strudel-harness

Licensed AGPL-3.0 (see `LICENSE` here), kept in its own directory so the AGPL
scope stays explicit.

`render.mjs` renders one Strudel composition to a WAV in plain Node, with no
browser, no audio device and no network:

    node render.mjs <composition.js> <out.wav> <seconds> <cps> <seed>

- every `fetch()` is rejected, so a pattern that asks for a remote sample fails;
- any engine-logged error fails the render (non-zero exit), never silence;
- `Math.random` is seeded, so repeated renders agree;
- the render context is handed to Strudel's own module-level context, so `room`
  and `delay` work (they were silently dropped without this).

Dependencies are pinned in `package.json` / `package-lock.json` (`npm ci`).
