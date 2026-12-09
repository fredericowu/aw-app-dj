"""One child process per engine. Each function takes a prepared song and writes
a raw WAV (any gain, float or PCM); the render contract in render.py does the
loudness normalisation and the checks, so engines never judge themselves.

A render reads only the song directory and the read-only assets directory,
writes only its work directory, and needs no environment variable: children get
a fixed minimal environment, never the caller's.
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STRUDEL_HARNESS = ROOT / "strudel-harness"
SC_PLUGINS = "/usr/lib/SuperCollider/plugins"
ENGINE_TIMEOUT_S = 900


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


def _run(cmd: list[str], work: Path, name: str) -> str:
    try:
        p = subprocess.run(cmd, cwd=work, env=child_env(work), capture_output=True, text=True,
                           timeout=ENGINE_TIMEOUT_S, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        raise EngineError(f"{name} timed out after {ENGINE_TIMEOUT_S} s")
    except FileNotFoundError as e:
        raise EngineError(f"{name} not installed: {e}")
    log = (p.stdout or "") + (p.stderr or "")
    (work / f"{name}.log").write_text(log)
    if p.returncode != 0:
        raise EngineError(f"{name} exited {p.returncode}: {_tail(log)}")
    return log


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


def versions(engine: str) -> str:
    if engine == "csound":
        return f"csound {_dpkg('csound')}"
    if engine == "scsynth":
        return f"supercollider-server {_dpkg('supercollider-server')}; supriya {_py_pkg('supriya')}"
    if engine == "strudel":
        return f"@strudel/core {_node_pkg('@strudel/core')}; @strudel/webaudio {_node_pkg('@strudel/webaudio')}; node-web-audio-api {_node_pkg('node-web-audio-api')}"
    if engine == "python":
        return f"pretty_midi {_py_pkg('pretty_midi')}; pyfluidsynth {_py_pkg('pyfluidsynth')}; fluidsynth {_dpkg('libfluidsynth3')}; pedalboard {_py_pkg('pedalboard')}"
    return "unknown"


def csound(song: dict, song_dir: Path, work: Path, assets: Path) -> Path:
    raw = work / "raw.wav"
    log = _run(["csound", "-d", "-W", "-3", "-o", str(raw), str(song_dir / song["entry"])], work, "csound")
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
          "--soundfont", str(assets / "GeneralUser-GS.sf2"), "--seed", str(song["seed"])], work, "python")
    if not raw.exists():
        raise EngineError("python song wrote no output")
    return raw


def strudel(song: dict, song_dir: Path, work: Path, assets: Path) -> Path:
    raw = work / "raw.wav"
    p = song.get("params", {})
    log = _run(["node", str(STRUDEL_HARNESS / "render.mjs"), str(song_dir / song["entry"]), str(raw),
                str(p.get("seconds", 60)), str(p.get("cps", 0.4)), str(song["seed"])], work, "strudel")
    if not raw.exists():
        raise EngineError("strudel wrote no output")
    return raw


def scsynth(song: dict, song_dir: Path, work: Path, assets: Path) -> Path:
    score, raw = work / "score.osc", work / "raw.wav"
    _run([sys.executable, "-I", str(song_dir / song["entry"]), "--out", str(score), "--seed", str(song["seed"])],
         work, "scsynth-score")
    log = _run(["scsynth", "-U", SC_PLUGINS, "-o", "2", "-N", str(score), "_", str(raw), "44100", "WAV", "float"],
               work, "scsynth")
    bad = [l for l in log.splitlines() if re.search(r"ERROR|FAILURE|not installed|Command not found", l)]
    if bad:
        raise EngineError(f"scsynth logged {len(bad)} error(s): {bad[0]}")
    if not raw.exists():
        raise EngineError("scsynth wrote no output")
    return raw


ENGINES = {"csound": csound, "python": python, "strudel": strudel, "scsynth": scsynth}
