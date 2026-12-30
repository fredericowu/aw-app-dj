"""The editor's "Try it": render the CURRENT, unsaved text as a throwaway draft and play it.

A draft is what a save would write (dj.edits.overlay) rendered through a second, lenient pipeline built from the same
blocks as dj.render.render, but it never creates a revision, a render_jobs row, a render_cache row, an activity event or a
queue entry. Files live under <data>/drafts/<id>/ only; the state lives in memory and is wiped on boot. At most CAP drafts
are kept, each for at most TTL_S. One draft renders at a time and one waits (a newer submit replaces the waiting one).
A draft never starts while a library render is queued or running, and holds the heavy lock while it renders, so a real
render and a draft never run together.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
import threading
import time
from pathlib import Path

import numpy as np
import soundfile as sf

from dj import checks, edits, engines, heavy, library, rendercache, render, sandbox
from dj import preview as previewmod

CAP = 3
TTL_S = 3600
WAIT_REASON = "waiting for a library render"
TOOL_REASON = "Try is not available for tool songs yet: Save and Render"
ACTIVE = ("waiting", "rendering", "ready")


def draft_id(doc: dict, files: dict[str, bytes], fingerprint: str) -> str:
    h = hashlib.sha256()
    h.update(json.dumps(doc, sort_keys=True, separators=(",", ":")).encode() + b"\0")
    for name in sorted(files):
        h.update(name.encode() + b"\0" + hashlib.sha256(files[name]).hexdigest().encode() + b"\0")
    h.update(str(fingerprint).encode())
    return h.hexdigest()[:16]


class Drafts:
    def __init__(self, lib, data: Path, jobs, image_id: dict, assets, idle_s: float = 1.0, clock=time.time, autostart: bool = True):
        self.lib, self.jobs, self.assets, self.idle_s, self.clock = lib, jobs, assets, idle_s, clock
        self.fingerprint = image_id["fingerprint"]
        self.root = Path(data) / "drafts"
        shutil.rmtree(self.root, ignore_errors=True)        # a restart forgets every draft
        self.root.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._items: dict[str, dict] = {}
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        if autostart:
            self.start()

    def start(self) -> None:
        if self._thread is None:
            self._thread = threading.Thread(target=self._loop, name="dj-drafts", daemon=True)
            self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()

    # -- API ------------------------------------------------------------------
    def submit(self, song_id: str, parent, files, remove, params, seed) -> dict:
        ov = edits.overlay(self.lib, song_id, parent, files, remove, params, seed, None)
        if ov["engine"] == "tool":
            raise ValueError(TOOL_REASON)
        doc, new = ov["doc"], ov["new"]
        if doc["entry"] not in new:
            raise ValueError(f"entry file {doc['entry']!r} is not among the files")
        did = draft_id(doc, new, self.fingerprint)
        with self._lock:
            self._sweep()
            cur = self._items.get(did)
            if cur is not None and cur["state"] in ACTIVE:
                return self._view(did, cur)
            if cur is not None:                              # a failed one is tried again
                self._drop(did)
            for k, v in list(self._items.items()):           # a newer submit replaces the waiting one
                if v["state"] == "waiting":
                    self._drop(k)
            while len(self._items) >= CAP:
                done = [(v["created_at"], k) for k, v in self._items.items() if v["state"] != "rendering"]
                if not done:
                    break
                self._drop(min(done)[1])
            src = self.root / did / "src"
            shutil.rmtree(self.root / did, ignore_errors=True)
            src.mkdir(parents=True)
            (src / "song.json").write_text(json.dumps(doc, indent=2))
            for name, data in new.items():
                (src / name).parent.mkdir(parents=True, exist_ok=True)
                (src / name).write_bytes(data)
            item = {"state": "waiting", "reason": None, "would_fail": [], "duration_s": None, "created_at": self.clock()}
            self._items[did] = item
            out = self._view(did, item)
        self._wake.set()
        return out

    def get(self, did: str) -> dict | None:
        with self._lock:
            self._sweep()
            item = self._items.get(did)
            return None if item is None else self._view(did, item)

    def audio_path(self, did: str) -> Path | None:
        with self._lock:
            self._sweep()
            item = self._items.get(did)
            if item is None or item["state"] != "ready":
                return None
            return self.root / did / "draft.preview.m4a"

    def wav_path(self, did: str) -> Path | None:
        """The ready draft's WAV (what the waveform route reads), or None for an unknown, expired or unfinished draft."""
        with self._lock:
            self._sweep()
            item = self._items.get(did)
            if item is None or item["state"] != "ready":
                return None
            return self.root / did / "draft.wav"

    # -- internals ------------------------------------------------------------
    @staticmethod
    def _view(did: str, item: dict) -> dict:
        return {"draft_id": did, "state": item["state"], "reason": item["reason"], "would_fail": list(item["would_fail"]),
                "duration_s": item["duration_s"]}

    def _drop(self, did: str) -> None:
        """Forget a draft: memory and directory together. Called under self._lock."""
        self._items.pop(did, None)
        shutil.rmtree(self.root / did, ignore_errors=True)

    def _sweep(self) -> None:
        now = self.clock()
        for k, v in list(self._items.items()):
            if v["state"] != "rendering" and now - v["created_at"] > TTL_S:
                self._drop(k)

    def _loop(self) -> None:
        try:
            os.nice(10)
        except OSError:
            pass
        while not self._stop.is_set():
            try:
                if not self._tick():
                    self._wake.wait(self.idle_s)
                    self._wake.clear()
            except Exception as e:      # the worker never dies
                print(f"drafts: worker error: {type(e).__name__}: {e}", flush=True)
                self._wake.wait(self.idle_s)

    def _tick(self) -> bool:
        """Run the waiting draft if the Library is idle. False when there is nothing to do (or it has to wait)."""
        with self._lock:
            self._sweep()
            did = next((k for k, v in self._items.items() if v["state"] == "waiting"), None)
        if did is None:
            return False
        if not heavy.LOCK.acquire(timeout=self.idle_s):
            self._note(did, WAIT_REASON)
            return False
        try:
            # heavy.LOCK first, THEN ask the jobs: run_one marks its row running before it takes the lock, so with the
            # lock held and no open row no library render is in flight, and one submitted later waits for this draft.
            if self.jobs is not None and self.jobs.busy():
                self._note(did, WAIT_REASON)
                return False
            with self._lock:
                item = self._items.get(did)
                if item is None or item["state"] != "waiting":      # replaced or expired meanwhile
                    return True
                item["state"], item["reason"] = "rendering", None
            self._run(did)
        finally:
            heavy.LOCK.release()
        return True

    def _note(self, did: str, reason: str) -> None:
        with self._lock:
            item = self._items.get(did)
            if item is not None and item["state"] == "waiting":
                item["reason"] = reason

    def _run(self, did: str) -> None:
        out: dict = {"state": "failed", "reason": "render failed", "would_fail": [], "duration_s": None}
        try:
            with rendercache.exclusive(self.lib.locks):
                out = self._render(self.root / did)
        except (engines.EngineError, ValueError) as e:
            out = {"state": "failed", "reason": str(e), "would_fail": [], "duration_s": None}
        except Exception as e:
            out = {"state": "failed", "reason": type(e).__name__, "would_fail": [], "duration_s": None}
        with self._lock:
            item = self._items.get(did)
            if item is not None:
                item.update(out)
                if out["state"] == "failed":
                    for n in ("draft.wav", "draft.preview.m4a"):
                        (self.root / did / n).unlink(missing_ok=True)

    def _render(self, d: Path) -> dict:
        """The render pipeline of dj.render.render built from its own blocks, lenient: the audio is written whatever the
        verdict says, and the verdict's reasons come back as would_fail."""
        src = d / "src"
        song = render.load_song(src)
        work = Path(tempfile.mkdtemp(prefix=f"dj-draft-{song['id']}-"))
        try:
            staged = render.stage(src, work)
            with sandbox.render_context(library.dir_source_sha256(src)):
                raw = engines.ENGINES[song["engine"]](song, staged, work, self.assets)
            x, sr = sf.read(raw, dtype="float64", always_2d=True)
            if x.shape[1] == 1:
                x = np.repeat(x, 2, axis=1)
            if sr != 44100:
                raise engines.EngineError(f"engine wrote {sr} Hz, expected 44100")
            gain_db = checks.normalise_gain_db(x, sr)
            pcm = checks.to_pcm16(x * 10 ** (gain_db / 20))
            stats = checks.analyse(pcm, sr)
            if checks.peak_overshoot_db(stats["peak_dbfs"]) > 0:
                # the same single measured retry as render(): a draft predicts what a saved render gets
                first_peak = round(checks.to_db(float(np.max(np.abs(x))) * 10 ** (gain_db / 20)), 3)
                gain_db -= checks.peak_overshoot_db(first_peak) + checks.RETRY_MARGIN_DB
                pcm = checks.to_pcm16(x * 10 ** (gain_db / 20))
                stats = checks.analyse(pcm, sr)
            reasons = checks.verdict(stats)
            wav = d / "draft.wav"
            sf.write(str(wav) + ".tmp.wav", pcm, sr, subtype="PCM_16")
            os.replace(str(wav) + ".tmp.wav", wav)
            try:
                previewmod.ensure(wav)
            except previewmod.PreviewError as e:
                raise engines.EngineError(str(e))
            return {"state": "ready", "reason": None, "would_fail": list(reasons), "duration_s": stats["duration_s"]}
        finally:
            shutil.rmtree(work, ignore_errors=True)
