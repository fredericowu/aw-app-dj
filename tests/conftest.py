"""Shared fixtures: a library in a temp data dir and a stand-in renderer (no engines needed)."""
import hashlib
import json
import subprocess

import pytest

from dj import library

IMAGE_ID = {"git_sha": "t", "toolchain_sha256": "ab" * 32, "fingerprint": "ab" * 8, "image_digest": None}
AUTHOR = {"kind": "agent", "slug": "coder", "run_id": "r1"}
PROV = {"kind": "original", "source_url": None, "licence": "CC0-1.0", "notes": ""}


def song_json(sid="s1", **kw):
    d = {"id": sid, "title": "T " + sid, "engine": "python", "entry": "song.py", "seed": 7, "params": {"a": 1}}
    d.update(kw)
    return d


class FakeRender:
    """Stands in for dj.render.render: writes a wav-ish file and a passing report; counts calls."""
    def __init__(self, ok=True, jitter=0.0):
        self.calls, self.ok, self.jitter = 0, ok, jitter

    def __call__(self, song_dir, out_dir, assets=None, **kw):
        self.calls += 1
        self.kw = kw
        song = json.loads((song_dir / "song.json").read_text())
        out_dir.mkdir(parents=True, exist_ok=True)
        body = (song_dir / song["entry"]).read_bytes() + b"|%d" % self.calls + b"x" * 1000
        (out_dir / f"{song['id']}.wav").write_bytes(body)
        rep = {"song_id": song["id"], "engine": song["engine"], "engine_version": {"x": "1"}, "seed": song["seed"],
               "pass": self.ok, "reason": "ok" if self.ok else "boom", "duration_s": 60.0 + self.jitter,
               "loudness_lufs": -16.0, "peak_dbfs": -3.0, "sha256": hashlib.sha256(body).hexdigest(), "wall_time_s": 0.1}
        (out_dir / f"{song['id']}.render.json").write_text(json.dumps(rep))
        return rep


@pytest.fixture(autouse=True)
def _no_sandbox_by_default(monkeypatch):
    """Unit tests run on hosts with no bubblewrap; tests of the sandbox itself turn it back on."""
    monkeypatch.setenv("DJ_SANDBOX", "off")


@pytest.fixture
def lib(tmp_path):
    lb = library.Library(tmp_path / "data")
    lb.init()
    return lb


@pytest.fixture
def made(lib):
    lib.create_song(song_json("s1"), {"song.py": b"print(1)\n"}, AUTHOR, PROV, note="first")
    return lib


def git(cwd, *args, check=True):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=check,
                          env={"PATH": "/usr/bin:/bin", "HOME": "/tmp", "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
                               "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"})


@pytest.fixture
def bare(tmp_path):
    p = tmp_path / "remote.git"
    git(tmp_path, "init", "-q", "--bare", "-b", "main", str(p))
    return p


class WavRender:
    """Stand-in renderer that writes a real short 44.1 kHz stereo WAV (a tone per song) and a passing report."""
    def __init__(self, seconds=30.0, ok=True):
        self.seconds, self.ok, self.calls = seconds, ok, 0

    def __call__(self, song_dir, out_dir, assets=None, **_kw):
        import numpy as np
        import soundfile as sf
        self.calls += 1
        song = json.loads((song_dir / "song.json").read_text())
        out_dir.mkdir(parents=True, exist_ok=True)
        wav = out_dir / f"{song['id']}.wav"
        t = np.arange(int(self.seconds * 44100)) / 44100
        f = 220 + 55 * (sum(map(ord, song["id"])) % 7)
        x = 0.25 * np.sin(2 * np.pi * f * t)
        sf.write(str(wav), np.stack([x, x], axis=1), 44100, subtype="PCM_16")
        rep = {"song_id": song["id"], "engine": song["engine"], "engine_version": {}, "seed": song["seed"], "pass": self.ok,
               "reason": "ok" if self.ok else "boom", "duration_s": self.seconds, "loudness_lufs": -16.0, "peak_dbfs": -12.0,
               "sha256": hashlib.sha256(wav.read_bytes()).hexdigest(), "wall_time_s": 0.1}
        (out_dir / f"{song['id']}.render.json").write_text(json.dumps(rep))
        return rep
