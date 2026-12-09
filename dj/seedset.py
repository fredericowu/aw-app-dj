"""Render a directory of songs through the render contract, one output dir each.

    python -m dj.seedset <songs_dir> <out_dir> [--assets DIR]

Used by the image build stage (exit non-zero if any song fails) and by first boot.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from dj import render


def song_dirs(songs: Path) -> list[Path]:
    return sorted(p for p in songs.iterdir() if (p / "song.json").is_file())


def render_all(songs: Path, out: Path, assets: Path, on_result=None) -> list[dict]:
    results = []
    for d in song_dirs(songs):
        try:
            rep = render.render(d, out / d.name, assets)
        except Exception as e:  # a malformed song must not stop the others
            rep = {"song_id": d.name, "engine": "unknown", "pass": False, "reason": f"malformed song: {e}"}
        results.append(rep)
        if on_result:
            on_result(rep)
    return results


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("songs", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--assets", type=Path, default=render.DEFAULT_ASSETS)
    a = ap.parse_args(argv)
    res = render_all(a.songs, a.out, a.assets,
                     lambda r: print(f"{r['song_id']:<24} {r['engine']:<8} {'PASS' if r['pass'] else 'FAIL'} {r.get('reason')}", flush=True))
    a.out.mkdir(parents=True, exist_ok=True)
    (a.out / "summary.json").write_text(json.dumps(res, indent=2) + "\n")
    return 0 if res and all(r["pass"] for r in res) else 1


if __name__ == "__main__":
    sys.exit(main())
