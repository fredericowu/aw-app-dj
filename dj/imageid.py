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
FILES = [ASSETS / "install-synths.sh", ASSETS / "install-instruments.sh", Path("/app/dj/dj_synth.py"),
         ASSETS / "apt-versions.txt", Path("/tmp/requirements.txt"), Path("/app/strudel-harness/package-lock.json"),
         ASSETS / "node-version.txt", ASSETS / "GeneralUser-GS.sf2", Path("/app/strudel-harness/render.mjs"), Path("/app/sonicpi-harness/render.rb"), ASSETS / "sonicpi" / "VERSION",
         Path("/app/dj/engines.py"), Path("/app/dj/checks.py"), Path("/app/dj/sandbox.py")]
SONGS = Path("/app/songs")


def toolchain_sha256(files=FILES) -> str:
    h = hashlib.sha256()
    for p in files:
        h.update(p.name.encode() + b"\0" + hashlib.sha256(p.read_bytes()).hexdigest().encode() + b"\0")
    return h.hexdigest()


def seed_sources(songs: Path = SONGS) -> list[str]:
    """Source hashes of the seed songs, in both forms they are rendered from: the committed directory
    (image build, dj.seedset) and the library revision it is imported as. A host that cannot run the
    sandbox may render exactly these and nothing else."""
    import tempfile
    from dj import library
    out = []
    with tempfile.TemporaryDirectory() as t:
        lib = library.Library(Path(t))
        lib.init()
        for d in sorted(p for p in songs.iterdir() if (p / "song.json").is_file()):
            out.append(library.dir_source_sha256(d))
            info = lib.import_seed(d)
            out.append(info["source_sha256"])
    return sorted(set(out))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--git-sha", default="unknown")
    ap.add_argument("--out", type=Path, default=ASSETS / "image-id.json")
    a = ap.parse_args(argv)
    a.out.write_text(json.dumps({"git_sha": a.git_sha, "toolchain_sha256": toolchain_sha256()}, indent=2) + "\n")
    (a.out.parent / "seed-sources.json").write_text(json.dumps({"sha256": seed_sources()}, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
