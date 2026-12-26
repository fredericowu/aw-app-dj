"""PUT /reverse/inbox/<name>: put an audio file in the inbox for callers with no filesystem (card 4415bf3b).

Written in 1 MiB chunks to a temp name and renamed on success, so a half upload is never visible to submit_audio_analysis.
A person's session or the workspace API key may upload; the file is data only (a later submit decides what happens to it)."""
from __future__ import annotations

import os
import uuid

from dj.reverse import jobs

CHUNK = 1 << 20


def register(router, get_data_dir) -> None:
    def put(req):
        try:
            name = jobs.check_name(req.rest)
        except ValueError as e:
            return req.send_json(400, {"error": str(e)})
        n = req.length()
        if n <= 0:
            return req.send_json(400, {"error": "empty body (Content-Length required)"})
        if n > jobs.MAX_BYTES:
            return req.send_json(413, {"error": "file_too_large", "detail": f"the limit is {jobs.MAX_BYTES >> 20} MB"})
        box = jobs.inbox_dir(get_data_dir())
        box.mkdir(parents=True, exist_ok=True)
        tmp, dest = box / f".{name}.{uuid.uuid4().hex}.part", box / name   # unique per request: concurrent PUTs of one name must not share a file
        got = 0
        try:
            req.h.connection.settimeout(60)         # a client that stops sending frees its thread after a minute
            with open(tmp, "wb") as f:
                while got < n:
                    chunk = req.h.rfile.read(min(CHUNK, n - got))
                    if not chunk:
                        break
                    f.write(chunk)
                    got += len(chunk)
            if got != n:
                return req.send_json(400, {"error": "short body"})
            os.replace(tmp, dest)
        finally:
            try:
                os.unlink(tmp)
            except OSError:
                pass
        req.send_json(200, {"file": name, "bytes": got})

    router.add("PUT", "/reverse/inbox/", put, prefix=True)
