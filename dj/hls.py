"""One long-lived ffmpeg child: raw s16le stereo PCM in on stdin, live HLS (AAC-LC 160 kb/s, 4 s MPEG-TS
segments) out into a directory. One encoder for the life of the process means no AAC priming gap at
any boundary. Times in the playlist are EXT-X-PROGRAM-DATE-TIME; the station anchors its timeline to them.

Restart: the playlist is rewritten from the next media sequence number (-start_number) with a leading
discontinuity, so sequence numbers only ever rise. Old segments are cleared at start.
"""
from __future__ import annotations

import calendar
import os
import re
import subprocess
import time
from pathlib import Path

SEGMENT_S = 4
LIST_SIZE = 8
KEEP_EXTRA = 8
PLAYLIST = "live.m3u8"
_SEG_RE = re.compile(r"seg(\d{8})\.ts$")


def parse_pdt(text: str) -> float:
    m = re.match(r"(\d{4})-(\d\d)-(\d\d)T(\d\d):(\d\d):(\d\d)(?:\.(\d+))?", text.strip())
    if not m:
        raise ValueError(text)
    y, mo, d, h, mi, s = (int(m.group(i)) for i in range(1, 7))
    return calendar.timegm((y, mo, d, h, mi, s)) + (float("0." + m.group(7)) if m.group(7) else 0.0)


def parse_playlist(text: str) -> dict:
    """{media_sequence, entries: [{seq, uri, duration, pdt, discontinuity}], ended}"""
    seq, entries, dur, pdt, disc, ended = 0, [], None, None, False, False
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("#EXT-X-MEDIA-SEQUENCE:"):
            seq = int(line.split(":", 1)[1])
        elif line.startswith("#EXT-X-DISCONTINUITY") and not line.startswith("#EXT-X-DISCONTINUITY-"):
            disc = True
        elif line.startswith("#EXT-X-PROGRAM-DATE-TIME:"):
            pdt = parse_pdt(line.split(":", 1)[1])
        elif line.startswith("#EXTINF:"):
            dur = float(line[8:].split(",")[0])
        elif line.startswith("#EXT-X-ENDLIST"):
            ended = True
        elif line and not line.startswith("#"):
            entries.append({"seq": seq + len(entries), "uri": line, "duration": dur, "pdt": pdt, "discontinuity": disc})
            dur, pdt, disc = None, None, False
    return {"media_sequence": seq, "entries": entries, "ended": ended}


def rewrite_playlist(text: str, route: str = "segment") -> str:
    """Segment URIs become <route>?n=<media sequence number>, so the playlist never names a file."""
    seq, out, n = 0, [], 0
    for line in text.splitlines():
        if line.startswith("#EXT-X-MEDIA-SEQUENCE:"):
            seq = int(line.split(":", 1)[1])
        if line and not line.startswith("#"):
            out.append(f"{route}?n={seq + n}")
            n += 1
        else:
            out.append(line)
    return "\n".join(out) + "\n"


def segment_path(directory: Path, n: int) -> Path:
    return Path(directory) / f"seg{int(n):08d}.ts"


def next_sequence(directory: Path) -> int:
    nums = [int(m.group(1)) for p in Path(directory).glob("seg*.ts") if (m := _SEG_RE.search(p.name))]
    try:
        old = parse_playlist((Path(directory) / PLAYLIST).read_text())
        nums += [e["seq"] for e in old["entries"]]
    except (OSError, ValueError):
        pass
    return max(nums) + 1 if nums else 0


class Hls:
    def __init__(self, directory: Path, ffmpeg: str | None = None, sr: int = 44100, live: bool = True,
                 segment_s: int = SEGMENT_S):
        self.dir = Path(directory)
        self.ffmpeg = ffmpeg or os.environ.get("DJ_FFMPEG") or "ffmpeg"
        self.sr, self.live, self.segment_s = sr, live, segment_s
        self.proc: subprocess.Popen | None = None
        self.start_number = 0
        self.written = 0              # frames given to this encoder instance
        self.started_at = 0.0

    def command(self) -> list[str]:
        flags = "program_date_time+temp_file"
        if self.live:
            flags += "+delete_segments"
        if self.start_number:
            flags += "+discont_start"
        return [self.ffmpeg, "-hide_banner", "-loglevel", "warning", "-nostdin",
                "-f", "s16le", "-ar", str(self.sr), "-ac", "2", "-i", "pipe:0",
                "-c:a", "aac", "-b:a", "160k", "-ar", str(self.sr), "-ac", "2",
                "-f", "hls", "-hls_time", str(self.segment_s),
                "-hls_list_size", str(LIST_SIZE if self.live else 0),
                "-hls_delete_threshold", str(KEEP_EXTRA), "-hls_flags", flags,
                "-start_number", str(self.start_number),
                "-hls_segment_filename", str(self.dir / "seg%08d.ts"), str(self.dir / PLAYLIST)]

    def start(self) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        self.start_number = next_sequence(self.dir)
        for p in list(self.dir.glob("seg*.ts*")) + [self.dir / PLAYLIST, self.dir / (PLAYLIST + ".tmp")]:
            p.unlink(missing_ok=True)
        log = open(self.dir.parent / "ffmpeg.log", "ab")
        self.proc = subprocess.Popen(self.command(), stdin=subprocess.PIPE, stdout=log, stderr=log)
        self.written, self.started_at = 0, time.time()

    def alive(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def write(self, pcm: bytes) -> bool:
        """False when the encoder is gone (the station restarts it)."""
        if not self.alive():
            return False
        try:
            self.proc.stdin.write(pcm)
            self.proc.stdin.flush()
        except (BrokenPipeError, OSError, ValueError):
            return False
        self.written += len(pcm) // 4
        return True

    def finish(self, timeout: float = 120.0) -> None:
        if self.proc is None:
            return
        try:
            self.proc.stdin.close()
        except OSError:
            pass
        try:
            self.proc.wait(timeout)
        except subprocess.TimeoutExpired:
            self.proc.kill()

    def stop(self) -> None:
        if self.proc is not None and self.alive():
            self.proc.kill()
            self.proc.wait()

    def playlist(self) -> dict | None:
        try:
            return parse_playlist((self.dir / PLAYLIST).read_text())
        except (OSError, ValueError):
            return None

    def anchor(self) -> float | None:
        """Epoch of this encoder instance's sample 0: the PROGRAM-DATE-TIME of its first segment."""
        pl = self.playlist()
        if not pl:
            return None
        for e in pl["entries"]:
            if e["seq"] == self.start_number and e["pdt"] is not None:
                return e["pdt"]
        return None

    def last_update(self) -> float | None:
        try:
            return (self.dir / PLAYLIST).stat().st_mtime
        except OSError:
            return None
