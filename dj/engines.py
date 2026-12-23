"""One child process per engine. Each function takes a prepared song and writes
a raw WAV (any gain, float or PCM); the render contract in render.py does the
loudness normalisation and the checks, so engines never judge themselves.

A render reads only the staged copy of the song directory and the read-only assets directory,
writes only its work directory, and needs no environment variable: children get
a fixed minimal environment, never the caller's, and run inside dj.sandbox.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STRUDEL_HARNESS = ROOT / "strudel-harness"
SONICPI_HARNESS = ROOT / "sonicpi-harness"
SONICPI_SAMPLES = "/usr/share/sonic-pi/samples"   # sonic-pi-samples (CC0), read through the sandbox's /usr bind
SC_PLUGINS = "/usr/lib/SuperCollider/plugins"
ENGINE_TIMEOUT_S = 900
SC_MEM_KB_DEFAULT = 262144         # scsynth -m: realtime memory pool in KB; its own default is 8192 (8 MB), which Sonic Pi
SC_MEM_KB_MAX = 2097152            # songs that build effects inside loops exhaust ("out of real time memory"); cap 2 GB
DEFAULT_STRUDEL_SECONDS = 180      # create_song stores this on a new strudel or sonicpi song that omits params.seconds;
                                   # the 60 s render fallback stays so stored (maybe cleared) revisions keep their length


class EngineError(RuntimeError):
    pass


def child_env(work: Path) -> dict[str, str]:
    home = work / "home"
    for sub in ("", ".config", ".local/share/SuperCollider/synthdefs", ".cache", "runtime"):
        (home / sub).mkdir(parents=True, exist_ok=True)
    (home / "runtime").chmod(0o700)
    return {
        "PATH": "/opt/venv/bin:/usr/local/bin:/usr/bin:/bin",
        "HOME": str(home),
        "LANG": "C.UTF-8",
        "TMPDIR": str(work),
        "XDG_CONFIG_HOME": str(home / ".config"),
        "XDG_DATA_HOME": str(home / ".local/share"),
        "XDG_CACHE_HOME": str(home / ".cache"),
        "XDG_RUNTIME_DIR": str(home / "runtime"),
        "PYTHONHASHSEED": "0",
    }


def _run(cmd: list[str], work: Path, name: str, assets: Path | None = None) -> str:
    """Every engine child goes through the sandbox: one place, so no engine can be forgotten."""
    from dj import sandbox
    return sandbox.run(cmd, work, name, assets=assets)


def _tail(log: str, n: int = 6) -> str:
    return " | ".join(l for l in log.strip().splitlines()[-n:])


def _dpkg(pkg: str) -> str:
    try:
        return subprocess.run(["dpkg-query", "-W", "-f=${Version}", pkg], capture_output=True, text=True,
                              timeout=20).stdout.strip() or "unknown"
    except Exception:
        return "unknown"


def _node_pkg(name: str) -> str:
    try:
        return json.loads((STRUDEL_HARNESS / "node_modules" / name / "package.json").read_text())["version"]
    except Exception:
        return "unknown"


def _py_pkg(name: str) -> str:
    from importlib import metadata
    try:
        return metadata.version(name)
    except Exception:
        return "unknown"


def _sonicpi_defs() -> str:
    try:
        return (Path("/opt/dj/assets/sonicpi/VERSION").read_text().strip().splitlines() or ["unknown"])[0]
    except OSError:
        return "unknown"


def versions(engine: str) -> str:
    if engine == "csound":
        return f"csound {_dpkg('csound')}"
    if engine == "scsynth":
        return f"supercollider-server {_dpkg('supercollider-server')}; supriya {_py_pkg('supriya')}"
    if engine == "strudel":
        return f"@strudel/core {_node_pkg('@strudel/core')}; @strudel/webaudio {_node_pkg('@strudel/webaudio')}; node-web-audio-api {_node_pkg('node-web-audio-api')}"
    if engine == "sonicpi":
        return (f"sonicpi harness on ruby {_dpkg('ruby3.2')}; synth defs {_sonicpi_defs()}; samples {_dpkg('sonic-pi-samples')}; "
                f"sc3-plugins {_dpkg('sc3-plugins-server')}; supercollider-server {_dpkg('supercollider-server')}")
    if engine == "python":
        return f"pretty_midi {_py_pkg('pretty_midi')}; pyfluidsynth {_py_pkg('pyfluidsynth')}; fluidsynth {_dpkg('libfluidsynth3')}; pedalboard {_py_pkg('pedalboard')}"
    if engine == "tool":
        return f"tool runner; {versions('python')}"
    return "unknown"


def csound(song: dict, song_dir: Path, work: Path, assets: Path) -> Path:
    raw = work / "raw.wav"
    log = _run(["csound", "-d", "-W", "-3", "-o", str(raw), str(song_dir / song["entry"])], work, "csound", assets)
    # Csound prints a plugin-directory complaint that is harmless for core opcodes,
    # so stderr noise is not an error: the exit code and this line are.
    m = re.search(r"(\d+) errors? in performance", log)
    if m and int(m.group(1)) > 0:
        raise EngineError(f"csound: {m.group(0)}")
    if not raw.exists():
        raise EngineError("csound wrote no output")
    return raw


def python(song: dict, song_dir: Path, work: Path, assets: Path) -> Path:
    raw = work / "raw.wav"
    _run([sys.executable, "-I", str(song_dir / song["entry"]), "--out", str(raw),
          "--soundfont", str(assets / "GeneralUser-GS.sf2"), "--seed", str(song["seed"])], work, "python", assets)
    if not raw.exists():
        raise EngineError("python song wrote no output")
    return raw


def strudel(song: dict, song_dir: Path, work: Path, assets: Path) -> Path:
    raw = work / "raw.wav"
    p = song.get("params", {})
    log = _run(["node", str(STRUDEL_HARNESS / "render.mjs"), str(song_dir / song["entry"]), str(raw),
                str(p.get("seconds", 60)), str(p.get("cps", 0.4)), str(song["seed"])], work, "strudel", assets)
    if not raw.exists():
        raise EngineError("strudel wrote no output")
    return raw


def scsynth(song: dict, song_dir: Path, work: Path, assets: Path) -> Path:
    score, raw = work / "score.osc", work / "raw.wav"
    _run([sys.executable, "-I", str(song_dir / song["entry"]), "--out", str(score), "--seed", str(song["seed"])],
         work, "scsynth-score", assets)
    return _nrt(score, raw, work, assets)


def sc_mem_kb() -> int:
    """scsynth realtime memory in KB from DJ_SCSYNTH_MEM_KB (read in the parent: children get no caller environment).
    Anything but a positive integer up to SC_MEM_KB_MAX falls back to the default. The pool only decides whether a
    render fails, never what a successful one sounds like, so it is not part of the toolchain fingerprint."""
    raw = os.environ.get("DJ_SCSYNTH_MEM_KB", "").strip()
    try:
        v = int(raw)
    except ValueError:
        return SC_MEM_KB_DEFAULT
    return v if 0 < v <= SC_MEM_KB_MAX else SC_MEM_KB_DEFAULT


def _nrt(score: Path, raw: Path, work: Path, assets: Path) -> Path:
    """The offline scsynth stage both score engines share, and its error scan."""
    log = _run(["scsynth", "-U", SC_PLUGINS, "-m", str(sc_mem_kb()), "-o", "2", "-N", str(score), "_", str(raw), "44100", "WAV", "float"],
               work, "scsynth", assets)
    bad = [l for l in log.splitlines() if re.search(r"ERROR|FAILURE|not installed|Command not found", l)]
    if bad:
        raise EngineError(f"scsynth logged {len(bad)} error(s): {bad[0]}")
    if not raw.exists():
        raise EngineError("scsynth wrote no output")
    return raw


def sonicpi(song: dict, song_dir: Path, work: Path, assets: Path) -> Path:
    """A Sonic Pi dialect song: our Ruby harness (real interpreter, virtual time) writes an OSC score that the
    same offline scsynth stage renders with Sonic Pi's own compiled synth defs and CC0 samples."""
    score, raw = work / "score.osc", work / "raw.wav"
    seconds = song.get("params", {}).get("seconds", 60)
    _run(["ruby", "--disable=gems", str(SONICPI_HARNESS / "render.rb"), str(song_dir / song["entry"]), str(score),
          str(seconds), str(song["seed"]), str(assets / "sonicpi" / "compiled"), SONICPI_SAMPLES],
         work, "sonicpi-score", assets)
    return _nrt(score, raw, work, assets)


def tool(song: dict, song_dir: Path, work: Path, assets: Path) -> Path:
    """A song made by a stored music tool. render.py staged the tool at <song_dir>/_tool and the
    cached renders of its inputs at <song_dir>/_inputs; the tool is a sandboxed Python program."""
    raw = work / "raw.wav"
    inputs = json.loads((song_dir / "_inputs.json").read_text()) if (song_dir / "_inputs.json").is_file() else []
    (work / "params.json").write_text(json.dumps(song.get("params", {}), sort_keys=True))
    (work / "inputs.json").write_text(json.dumps(inputs))
    _run([sys.executable, "-I", str(song_dir / "_tool" / "tool.py"), "--params", str(work / "params.json"),
          "--inputs", str(work / "inputs.json"), "--out", str(raw), "--seed", str(song["seed"]),
          "--soundfont", str(assets / "GeneralUser-GS.sf2")], work, "tool", assets)
    if not raw.exists():
        raise EngineError("tool wrote no output")
    return raw


ENGINES = {"csound": csound, "python": python, "strudel": strudel, "scsynth": scsynth, "sonicpi": sonicpi, "tool": tool}
