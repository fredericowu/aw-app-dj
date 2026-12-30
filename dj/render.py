"""The render contract: song directory in, output directory out.

    python -m dj.render <song_dir> <out_dir> [--assets DIR]

Writes <song-id>.wav (44.1 kHz stereo 16-bit) and <song-id>.render.json. The WAV
is written only when every check passes. Exit status is 0 on pass, 1 on any
failure (engine error or failed check), 2 on a malformed song. Needs no
environment variable and no network.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

import numpy as np
import soundfile as sf

from dj import checks, engines, library, peaklimit, sandbox, scorecard

DEFAULT_ASSETS = Path("/opt/dj/assets")
REQUIRED = ("id", "title", "engine", "entry", "seed")
# Floor of the render contract before v0.33.0 (55-200 s). A revision cleared under it keeps airing down to this floor:
# the 60 s minimum applies to new clearances only. Kept here, not in checks.py, because checks.py is part of the toolchain
# fingerprint and changing it would re-render the whole cleared library.
GRANDFATHER_MIN_DURATION_S = 55.0


def grandfather_duration(reasons: list[str], stats: dict) -> tuple[list[str], str | None]:
    """(reasons without the duration reason, warning) when the only duration fault is a length between the old and the
    new floor; otherwise (reasons, None)."""
    d = stats["duration_s"]
    if not GRANDFATHER_MIN_DURATION_S <= d < checks.MIN_DURATION_S:
        return reasons, None
    kept = [r for r in reasons if not r.startswith("duration ")]
    if len(kept) == len(reasons):
        return reasons, None
    return kept, (f"duration {d} s is below the {checks.MIN_DURATION_S:g} s minimum: kept on air because this revision was "
                  f"cleared under the earlier {GRANDFATHER_MIN_DURATION_S:g} s floor")


def load_song(song_dir: Path) -> dict:
    song = json.loads((song_dir / "song.json").read_text())
    missing = [k for k in REQUIRED if k not in song]
    if missing:
        raise ValueError(f"song.json missing {missing}")
    if song["engine"] not in engines.ENGINES:
        raise ValueError(f"unknown engine {song['engine']!r}")
    if not (song_dir / song["entry"]).is_file():
        raise ValueError(f"entry file {song['entry']!r} not found")
    return song


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _atomic_write(path: Path, data: bytes) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def stage(song_dir: Path, work: Path, tool_dir: Path | None = None, inputs: list[Path] | None = None) -> Path:
    """Copy the song (and, for a tool song, the tool and the cached renders of its inputs) into the
    scratch area. The sandbox sees only the scratch area, so the engine is handed this copy."""
    dst = work / "src"
    shutil.copytree(song_dir, dst, ignore=shutil.ignore_patterns("revision.json", "renders.json"))
    if tool_dir is not None:
        shutil.copytree(tool_dir, dst / "_tool", ignore=shutil.ignore_patterns("revision.json"))
    names = []
    for i, wav in enumerate(inputs or []):
        (dst / "_inputs").mkdir(exist_ok=True)
        shutil.copyfile(wav, dst / "_inputs" / f"{i}.wav")
        names.append(str(dst / "_inputs" / f"{i}.wav"))
    if tool_dir is not None:
        (dst / "_inputs.json").write_text(json.dumps(names))
    return dst


def render(song_dir: Path, out_dir: Path, assets: Path = DEFAULT_ASSETS, tool_dir: Path | None = None,
           inputs: list[Path] | None = None, grandfathered: bool = False) -> dict:
    """grandfathered: this revision is already cleared, so a length in 55-60 s is a warning, not a failure."""
    song = load_song(song_dir)
    source_sha = library.dir_source_sha256(song_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    report = {"song_id": song["id"], "title": song["title"], "engine": song["engine"],
              "engine_version": engines.versions(song["engine"]), "seed": song["seed"],
              "pass": False, "reason": [], "sandboxed": False}
    t0 = time.monotonic()
    work = Path(tempfile.mkdtemp(prefix=f"dj-{song['id']}-"))
    wav_path = out_dir / f"{song['id']}.wav"
    try:
        try:
            if song["engine"] == "tool" and tool_dir is None:
                raise engines.EngineError("tool song rendered without its tool")
            staged = stage(song_dir, work, tool_dir, inputs)
            with sandbox.render_context(source_sha):
                raw = engines.ENGINES[song["engine"]](song, staged, work, assets)
            x, sr = sf.read(raw, dtype="float64", always_2d=True)
            if x.shape[1] == 1:
                x = np.repeat(x, 2, axis=1)
            if sr != 44100:
                raise engines.EngineError(f"engine wrote {sr} Hz, expected 44100")
            gain_db = checks.normalise_gain_db(x, sr)
            pcm = checks.to_pcm16(x * 10 ** (gain_db / 20))
            stats = checks.analyse(pcm, sr)
            stats["gain_db_applied"] = round(gain_db, 3)
            if checks.peak_overshoot_db(stats["peak_dbfs"]) > 0 and peaklimit.carries_band_mute((staged / song["entry"]).read_text(errors="replace")):
                # a band-mute revision: limit the peaks the mute left standing and normalise again, instead of the cut that would
                # leave the loudness out of tolerance (dj/peaklimit.py). gain_db_applied is the gain before limiting.
                first_peak = round(checks.to_db(float(np.max(np.abs(x))) * 10 ** (gain_db / 20)), 3)
                y, gain_db, info = peaklimit.normalise_limited(x, sr, gain_db)
                pcm = checks.to_pcm16(y)
                stats = checks.analyse(pcm, sr)
                stats["gain_db_applied"] = round(gain_db, 3)
                report["peak_limiter"] = {**info, "first_peak_dbfs": first_peak}
            elif checks.peak_overshoot_db(stats["peak_dbfs"]) > 0:
                # One measured retry: scale down by the overshoot (plus a small margin) and judge again with the
                # same, unchanged checks. The overshoot is measured on the float signal, because the 16-bit
                # conversion saturates at full scale and would hide how far over the peak really was.
                first = stats
                first_peak = round(checks.to_db(float(np.max(np.abs(x))) * 10 ** (gain_db / 20)), 3)
                over = checks.peak_overshoot_db(first_peak)
                cut = over + checks.RETRY_MARGIN_DB
                gain_db -= cut
                pcm = checks.to_pcm16(x * 10 ** (gain_db / 20))
                stats = checks.analyse(pcm, sr)
                stats["gain_db_applied"] = round(gain_db, 3)
                report["peak_retry"] = {"first_peak_dbfs": first_peak, "over_db": round(over, 3),
                                        "cut_db": round(cut, 3), "retry_peak_dbfs": stats["peak_dbfs"],
                                        "passed": not checks.verdict(stats)}
            report["sandboxed"] = sandbox.last_run_sandboxed()
            report.update(stats)
            reasons = checks.verdict(stats)
            if grandfathered:
                reasons, warning = grandfather_duration(reasons, stats)
                if warning:
                    report["warnings"] = [warning]
            if reasons and "peak_retry" in report:
                r = report["peak_retry"]
                reasons.append(f"auto-retry cut {r['cut_db']} dB (first peak {r['first_peak_dbfs']} dBFS, {r['over_db']} dB too loud) "
                               f"and still failed; the DJ will revise the mix")
            report["reason"] = reasons
            report["pass"] = not reasons
            if report["pass"]:
                # Same step, same samples as the published file: the scorecard is a pure function of the audio and song.json's declared bpm/key.
                report["scorecard"] = scorecard.analyse(pcm, sr, scorecard.declared_of(song), stats)
                sf.write(str(wav_path) + ".tmp.wav", pcm, sr, subtype="PCM_16")
                os.replace(str(wav_path) + ".tmp.wav", wav_path)
                report["sha256"] = _sha256(wav_path)
        except (engines.EngineError, ValueError) as e:
            report["reason"] = [str(e)]
    finally:
        shutil.rmtree(work, ignore_errors=True)
    if not report["pass"] and wav_path.exists():
        wav_path.unlink()   # never leave a stale file next to a failing report
    report["wall_time_s"] = round(time.monotonic() - t0, 2)
    report["reason"] = "; ".join(report["reason"]) if report["reason"] else "ok"
    _atomic_write(out_dir / f"{song['id']}.render.json",
                  (json.dumps(report, indent=2) + "\n").encode())
    return report


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="dj.render")
    ap.add_argument("song_dir", type=Path)
    ap.add_argument("out_dir", type=Path)
    ap.add_argument("--assets", type=Path, default=DEFAULT_ASSETS)
    a = ap.parse_args(argv)
    try:
        rep = render(a.song_dir, a.out_dir, a.assets)
    except (ValueError, OSError, json.JSONDecodeError) as e:
        print(f"malformed song: {e}", file=sys.stderr)
        return 2
    print(json.dumps({k: rep.get(k) for k in ("song_id", "engine", "pass", "reason", "duration_s", "peak_dbfs", "loudness_lufs", "wall_time_s")}))
    return 0 if rep["pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
