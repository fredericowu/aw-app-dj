"""Write /opt/dj/assets/image-id.json at image build: git_sha and the toolchain hash.

toolchain_sha256 covers everything that can change what an engine renders; its first 16 hex
characters are the toolchain fingerprint that keys the render cache. image_digest is not
knowable from inside a build (card 07 supplies it at runtime as DJ_IMAGE_DIGEST).
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

ASSETS = Path("/opt/dj/assets")
FILES = [ASSETS / "apt-versions.txt", Path("/tmp/requirements.txt"), Path("/app/strudel-harness/package-lock.json"),
         ASSETS / "node-version.txt", ASSETS / "GeneralUser-GS.sf2", Path("/app/strudel-harness/render.mjs"),
         Path("/app/dj/engines.py"), Path("/app/dj/checks.py")]


def toolchain_sha256(files=FILES) -> str:
    h = hashlib.sha256()
    for p in files:
        h.update(p.name.encode() + b"\0" + hashlib.sha256(p.read_bytes()).hexdigest().encode() + b"\0")
    return h.hexdigest()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--git-sha", default="unknown")
    ap.add_argument("--out", type=Path, default=ASSETS / "image-id.json")
    a = ap.parse_args(argv)
    a.out.write_text(json.dumps({"git_sha": a.git_sha, "toolchain_sha256": toolchain_sha256()}, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
