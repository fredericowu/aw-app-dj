"""Offline station set: the four seeds, cleared, run through the real mixer and real ffmpeg faster than real
time, decoded back to a WAV and measured (checks B and C of Agents FM 03).

    python -m dj.stationset --out DIR [--songs DIR] [--data DIR] [--tracks N]

Writes DIR/station-set.wav, DIR/station-set.json (every measurement and verdict) and DIR/hls/. Exit 0 only
when every check passes. Runs with --network none in the image job.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
import soundfile as sf

from dj import checks, firstboot, hls, library, rendercache, station, stationdb
from dj import mixer as mx

SR = mx.SR
ALIGN_TOL_S = 0.25
LOUD_TOL_LU = 3.0
DURATION_TOL_S = 0.1


def prepare(data: Path, songs: Path, assets: Path, render_fn=None, image_id=None):
    """Import and render the seed set, then clear the current revision of every song (tests clear through the library)."""
    firstboot.run(songs, Path("/nonexistent-baked"), data, assets, render_fn=render_fn, image_id=image_id)
    lib = library.Library(data)
    for sid in lib.song_ids():
        lib.clear(sid, (lib.meta(sid) or {}).get("current_revision", 1), "stationset", "offline set")
    return lib


def air(lib, data: Path, out: Path, tracks: int, assets: Path, render_fn=None, image_id=None, ffmpeg=None):
    """Run `tracks` rotation tracks through the real mixer into real ffmpeg, as fast as it will go."""
    conn = stationdb.open_db(data / "station.db")
    rc = rendercache.RenderCache(conn, lib, image_id=image_id, assets=assets, render_fn=render_fn)
    sink = hls.Hls(out / "hls", ffmpeg=ffmpeg, live=False)
    st = station.Station(lib, conn, sink, rc=rc, free_pcm=False)
    st.limit = tracks
    now = 0.0
    while True:
        now += 1.0
        st.step(now)
        if st._eid >= tracks and st.mixer.remaining_s() <= 0:
            break
        if not st.pump(SR):
            raise RuntimeError("encoder died")
        if now > 3600:
            raise RuntimeError("set did not complete")
    sink.finish()
    return st, sink


def decode(playlist: Path, wav: Path, ffmpeg: str = "ffmpeg") -> None:
    subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", str(playlist), "-ar", str(SR), "-ac", "2",
                    "-c:a", "pcm_s16le", str(wav)], check=True)


def _lag(decoded: np.ndarray, track: np.ndarray, expect: int, search: int) -> float:
    """Seconds by which `track` sits later in `decoded` than `expect` (negative: earlier)."""
    lo = max(0, expect - search)
    d = decoded[lo:expect + len(track) + search]
    n = len(d) + len(track)
    f = 1 << (n - 1).bit_length()
    c = np.fft.irfft(np.fft.rfft(d, f) * np.conj(np.fft.rfft(track, f)), f)[:len(d) - len(track) + 1]
    return (int(np.argmax(c)) + lo - expect) / SR


def analyse(st, sink, wav: Path) -> dict:
    pl = sink.playlist()
    anchor = sink.anchor()
    ents = [(e, e["placed"]) for e in st.entries]
    planned = (st.mixer.planned_end) / SR
    pcm, sr = sf.read(str(wav), dtype="int16", always_2d=True)
    x = pcm.astype(np.float64) / 32768.0
    stats = checks.analyse(pcm, sr)
    rep: dict = {"planned_s": round(planned, 3), "decoded_s": stats["duration_s"], "stats": stats,
                 "tracks": [e["song_id"] for e, _ in ents]}
    rep["duration_ok"] = abs(stats["duration_s"] - planned) <= DURATION_TOL_S
    rep["clipped_ok"] = stats["clipped_samples"] == 0
    rep["peak_ok"] = stats["peak_dbfs"] <= -1.0
    rep["quiet_windows_ok"] = not stats["quiet_windows_s"]
    # 3 s loudness windows (hop 1 s) that touch an overlap
    worst, per = 0.0, []
    for (e0, a), (e1, b) in zip(ents, ents[1:]):
        lo, hi = b.start / SR, a.end / SR
        vals = []
        t = max(0.0, lo - 3.0)
        while t + 3.0 <= min(hi + 3.0, len(x) / SR):
            vals.append(round(checks.integrated_lufs(x[int(t * SR):int((t + 3.0) * SR)], SR), 2))
            t += 1.0
        dev = max(abs(v - checks.TARGET_LUFS) for v in vals) if vals else 99.0
        per.append({"overlap_s": [round(lo, 2), round(hi, 2)], "windows": vals, "max_dev_lu": round(dev, 2)})
        worst = max(worst, dev)
    rep["overlaps"] = per
    rep["loudness_ok"] = bool(per) and worst <= LOUD_TOL_LU
    # check C: the timeline tiles the programme and agrees with the audio and the playlist
    tl = [st._view(e) for e, _ in ents]
    rep["timeline"] = tl
    tile = bool(tl) and anchor is not None and abs(tl[0]["start"] - anchor) < 1e-6
    for p, n in zip(tl, tl[1:]):
        tile = tile and n["start"] <= p["end"] + 1e-6 and abs((p["end"] - n["start"]) - n["fade_in_s"]) < 0.01
    rep["overlap_entries_ok"] = all(sum(1 for t in tl if t["start"] <= (m["start"] + 0.01) < t["end"]) == 2 for m in tl[1:] if m["fade_in_s"] > 0)
    rep["tiles_ok"] = bool(tile)
    mono = x.mean(axis=1)
    lags = []
    for e, p in ents[1:]:
        off = int(p.fade_in + 2 * SR)
        win = p.pcm[off:off + 4 * SR].astype(np.float64).mean(axis=1)
        lags.append(round(_lag(mono, win, p.start + off, SR), 3))
    rep["audio_alignment_s"] = lags
    rep["alignment_ok"] = bool(lags) and max(abs(v) for v in lags) <= ALIGN_TOL_S
    cum, pdt_dev = 0.0, 0.0
    for e in pl["entries"]:
        if e["pdt"] is not None:
            pdt_dev = max(pdt_dev, abs((e["pdt"] - anchor) - cum))
        cum += e["duration"]
    rep["pdt_vs_extinf_dev_s"] = round(pdt_dev, 3)
    rep["pdt_ok"] = pdt_dev <= ALIGN_TOL_S
    keys = ("duration_ok", "clipped_ok", "peak_ok", "quiet_windows_ok", "loudness_ok", "tiles_ok", "overlap_entries_ok",
            "alignment_ok", "pdt_ok")
    rep["ok"] = all(rep[k] for k in keys)
    return rep


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--songs", type=Path, default=firstboot.DEFAULTS["songs"])
    ap.add_argument("--data", type=Path)
    ap.add_argument("--assets", type=Path, default=firstboot.DEFAULTS["assets"])
    ap.add_argument("--tracks", type=int, default=4)
    a = ap.parse_args(argv)
    data = a.data or Path(tempfile.mkdtemp(prefix="dj-set-"))
    a.out.mkdir(parents=True, exist_ok=True)
    lib = prepare(data, a.songs, a.assets)
    st, sink = air(lib, data, a.out, a.tracks, a.assets)
    wav = a.out / "station-set.wav"
    decode(a.out / "hls" / hls.PLAYLIST, wav, sink.ffmpeg)
    rep = analyse(st, sink, wav)
    (a.out / "station-set.json").write_text(json.dumps(rep, indent=2) + "\n")
    print(json.dumps({k: v for k, v in rep.items() if k not in ("timeline", "overlaps", "stats")}, indent=1))
    return 0 if rep["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
