"""Lazy AAC preview of a cached render, kept beside the WAV so the render cache's eviction removes both.

A browser cannot play the 44.1 kHz stereo WAV masters at a reasonable size; the preview is the same audio as
AAC-LC 128 kb/s in an MP4 container (audio/mp4, which Safari and hls.js-capable browsers all decode)."""
from __future__ import annotations

import os
import subprocess
import threading
from pathlib import Path

_LOCK = threading.Lock()
_BUSY: dict[str, threading.Lock] = {}
TIMEOUT_S = 180


class PreviewError(Exception):
    pass


def preview_path(wav: Path) -> Path:
    return wav.with_name(wav.stem + ".preview.m4a")


def ensure(wav: Path, ffmpeg: str | None = None) -> Path:
    """The preview file for this WAV, transcoding it once on first request."""
    out = preview_path(wav)
    if out.is_file() and out.stat().st_mtime >= wav.stat().st_mtime:
        return out
    with _LOCK:
        gate = _BUSY.setdefault(str(out), threading.Lock())
    with gate:
        if out.is_file() and out.stat().st_mtime >= wav.stat().st_mtime:
            return out
        tmp = out.with_name(out.name + ".tmp")
        cmd = [ffmpeg or os.environ.get("DJ_FFMPEG") or "ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
               "-i", str(wav), "-vn", "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", "-f", "mp4", str(tmp)]
        try:
            r = subprocess.run(cmd, capture_output=True, timeout=TIMEOUT_S)
        except (OSError, subprocess.TimeoutExpired) as e:
            tmp.unlink(missing_ok=True)
            raise PreviewError(f"preview transcode failed: {type(e).__name__}")
        if r.returncode != 0 or not tmp.is_file():
            tmp.unlink(missing_ok=True)
            raise PreviewError("preview transcode failed")
        os.replace(tmp, out)
        return out


def parse_range(header: str | None, size: int):
    """(start, end) inclusive for a single bytes range, None for no/unsatisfiable header, 'bad' for a malformed one."""
    if not header:
        return None
    if not header.startswith("bytes=") or "," in header:
        return "bad"
    a, _, b = header[6:].partition("-")
    try:
        if a == "":
            n = int(b)
            if n <= 0:
                return "bad"
            return max(0, size - n), size - 1
        start = int(a)
        end = int(b) if b else size - 1
    except ValueError:
        return "bad"
    if start >= size or end < start:
        return "bad"
    return start, min(end, size - 1)


def send_ranged(req, f: Path, etag: str, extra: dict | None = None) -> None:
    """Send the preview file `f` (audio/mp4) with ETag revalidation and single-range support. `extra` headers are added
    to the 200, 206 and 416 answers (not to the 304)."""
    size = f.stat().st_size
    rng = parse_range(req.h.headers.get("Range"), size)
    hdr = {"Accept-Ranges": "bytes", "Cache-Control": "private, no-cache", "ETag": etag}
    if etag in [t.strip().removeprefix("W/") for t in (req.h.headers.get("If-None-Match") or "").split(",")]:
        return req.send(304, b"", None, hdr)
    if extra:
        hdr.update(extra)
    if rng == "bad":
        return req.send(416, b"", None, dict(hdr, **{"Content-Range": f"bytes */{size}"}))
    if rng is None:
        return req.send(200, f.read_bytes(), "audio/mp4", hdr)
    a, b = rng
    with open(f, "rb") as fh:
        fh.seek(a)
        data = fh.read(b - a + 1)
    req.send(206, data, "audio/mp4", dict(hdr, **{"Content-Range": f"bytes {a}-{b}/{size}"}))
