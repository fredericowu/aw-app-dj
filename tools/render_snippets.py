"""Render every cookbook snippet in knowledge/snippets/<engine>/ through the real engine code and check the audio.

Run inside the DJ image (the engines live there), with the knowledge tree at /app/knowledge or given as argv[1]:

    docker run --rm -i --network none -e DJ_SANDBOX=off dj-image:ci python - < tools/render_snippets.py
    docker run --rm -i --network none -e DJ_SANDBOX=off -v "$PWD/knowledge:/k:ro" <image> python - /k < tools/render_snippets.py

A snippet passes when its engine exits 0 and writes audio that is finite, longer than 1 s and not silent (peak above
-50 dBFS) with no silent second (RMS below -60 dBFS) and, for integer-PCM output, no sample at full scale, so every section of the demo sounds. Snippets are short sketches, so the 55-200 s / -16 LUFS station checks do not apply here. A snippet may set
its render length with a `@render seconds=N cps=X` comment (Strudel: seconds and cps; Sonic Pi: seconds). Prints one line per snippet, exits 1 on any
failure. Writes nothing outside a temporary directory.
"""
import json
import math
import re
import shutil
import sys
import tempfile
import time
from pathlib import Path

import numpy as np
import soundfile as sf

sys.path.insert(0, "/app")
from dj import engines  # noqa: E402

ROOT = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("/app/knowledge")
ASSETS = Path("/opt/dj/assets")
SUFFIX = {"csound": ".csd", "strudel": ".js", "python": ".py", "scsynth": ".py", "sonicpi": ".rb"}
ONLY = set(sys.argv[2:])


def render(engine: str, path: Path) -> dict:
    text = path.read_text()
    m = re.search(r"@render\s+seconds=([\d.]+)(?:\s+cps=([\d.]+))?", text)
    params = {"seconds": float(m.group(1)) if m else 8, "cps": float(m.group(2)) if m and m.group(2) else 0.5}
    work = Path(tempfile.mkdtemp(prefix="snip-"))
    try:
        src = work / "src"
        src.mkdir()
        shutil.copy(path, src / path.name)
        song = {"id": path.stem, "title": path.stem, "engine": engine, "entry": path.name, "seed": 7, "params": params}
        out = work / "out"
        out.mkdir()
        t0 = time.time()
        raw = getattr(engines, engine)(song, src, out, ASSETS)
        x, sr = sf.read(str(raw), always_2d=True)
        info = sf.info(str(raw))
        # An engine that writes integer PCM (Csound: 24-bit) saturates at full scale; later normalising cannot undo it.
        clipped = int(np.count_nonzero(np.abs(x) >= 1.0 - 2.0 ** -15)) if info.subtype.startswith("PCM") else 0
        peak = float(np.max(np.abs(x))) if x.size else 0.0
        dur = len(x) / sr if sr else 0.0
        quiet = [i for i in range(int(dur)) if np.sqrt(np.mean(x[i * sr:(i + 1) * sr] ** 2)) < 10 ** (-60 / 20)]
        ok = bool(np.all(np.isfinite(x))) and dur > 1.0 and peak > 10 ** (-50 / 20) and not quiet and not clipped
        return {"ok": ok, "quiet_seconds": quiet, "clipped_samples": clipped, "seconds": round(dur, 2), "peak_dbfs": round(20 * math.log10(peak), 1) if peak > 0 else None,
                "render_s": round(time.time() - t0, 1)}
    except Exception as e:  # engine error: report, keep going
        return {"ok": False, "error": f"{type(e).__name__}: {str(e)[:400]}"}
    finally:
        shutil.rmtree(work, ignore_errors=True)


def main() -> int:
    failed, n = 0, 0
    for engine, suf in SUFFIX.items():
        for p in sorted((ROOT / "snippets" / engine).glob(f"*{suf}")):
            if ONLY and p.stem not in ONLY and f"{engine}/{p.name}" not in ONLY:
                continue
            n += 1
            r = render(engine, p)
            failed += not r["ok"]
            print(json.dumps({"snippet": f"{engine}/{p.name}", **r}), flush=True)
    print(json.dumps({"snippets": n, "failed": failed}))
    return 1 if failed or not n else 0


if __name__ == "__main__":
    sys.exit(main())
