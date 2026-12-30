"""DJ service: /healthz at once, engine report and library/mirror status on guarded paths.

First boot imports the seed songs and renders them in a background thread into the data volume
(/data = $AW_APP_DATA). The service never waits for it. A mirror thread commits the library and
pushes it every 30 s when a token has been armed through POST /mirror/credential (held in memory
only: never echoed, never stored, no GET counterpart).
"""
import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from dj.reverse import jobs as reverse_jobs
from dj import reverse_api, autoclear, dj_api, djtools, drafts, drafts_api, editor, editor_api, editortools, firstboot, hls, httpapi, library, library_api, mcp_server, mirror, onair, renderjobs, sandbox, station, station_api, stationdb, ui, visual_api
from dj import requests as djrequests

DATA = firstboot.DEFAULTS["data"]
CREDENTIAL_LIMIT = 4096

STATE = {"lib": None, "mirror": None, "conn": None, "station": None, "jobs": None, "requests": None, "editor": None}
ROUTER = httpapi.Router()


def init_state(data: Path, remote: str = "", branch: str = "main") -> dict:
    lib = library.Library(data)
    lib.init()
    conn = stationdb.open_db(data / "station.db")
    STATE.update(lib=lib, conn=conn, mirror=mirror.Mirror(lib, conn, remote, branch))
    return STATE


def _ok(req):
    req.send_json(200, {"ok": True, "app": "dj"})


def _engines(req):
    req.send_json(200, firstboot.check(DATA))


def _sandbox_check(req):
    req.send_json(200, sandbox.check())


def _library_status(req):
    req.send_json(200, STATE["lib"].status()) if STATE["lib"] else req.send_json(404, {"error": "not found"})


def _mirror_status(req):
    req.send_json(200, STATE["mirror"].status()) if STATE["mirror"] else req.send_json(404, {"error": "not found"})


def _mirror_post(req):
    if not STATE["mirror"]:
        return req.send_json(404, {"error": "not found"})
    if req.path == "/mirror/credential":
        if req.length() > CREDENTIAL_LIMIT:
            return req.send_json(413, {"error": "body too large"})
        STATE["mirror"].arm(req.body(CREDENTIAL_LIMIT).decode("utf-8", "ignore"))
        threading.Thread(target=STATE["mirror"].tick, kwargs={"force": True}, daemon=True).start()
        return req.send_json(204)
    if req.length():
        req.body(CREDENTIAL_LIMIT)
    req.send_json(200, STATE["mirror"].tick(force=True))


# Skeleton paths are kept exactly as they were; nothing public is added or changed here.
for _p in ("/healthz", "/", "/public/ping"):
    ROUTER.add("GET", _p, _ok)
ROUTER.add("GET", "/engines/check", _engines)
ROUTER.add("GET", "/sandbox/check", _sandbox_check)
ROUTER.add("GET", "/library/status", _library_status)
ROUTER.add("GET", "/mirror/status", _mirror_status)
ROUTER.add("POST", "/mirror/credential", _mirror_post)
ROUTER.add("POST", "/mirror/sync", _mirror_post)
station_api.register(ROUTER, lambda: STATE["station"], lambda: STATE["lib"])
dj_api.register(ROUTER, lambda: STATE["requests"])
editor_api.register(ROUTER, lambda: STATE["editor"])
library_api.register(ROUTER, lambda: STATE["lib"], lambda: STATE["station"], lambda: STATE["jobs"])
drafts_api.register(ROUTER, lambda: STATE.get("drafts"))
visual_api.register(ROUTER)
onair.register(ROUTER, onair.OnAir(lambda: STATE["lib"], lambda: STATE["station"], lambda: STATE["requests"]))
reverse_api.register(ROUTER, lambda: DATA)
ui.register(ROUTER)


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        ROUTER.dispatch(self, "GET")

    def do_HEAD(self):
        ROUTER.dispatch(self, "HEAD")

    def do_POST(self):
        ROUTER.dispatch(self, "POST")

    def do_PUT(self):
        ROUTER.dispatch(self, "PUT")

    def do_DELETE(self):
        ROUTER.dispatch(self, "DELETE")

    def log_message(self, *a):
        pass


def _first_boot():
    try:
        firstboot.run(**{k: v for k, v in firstboot.DEFAULTS.items()})
    except Exception as e:  # the service stays up; the doctor check reports the failure
        try:
            firstboot._write(DATA / "engine-report.json", {"state": "complete", "started_at": 0, "finished_at": 0,
                                                           "engines": [], "error": str(e)})
        except OSError:
            pass


def _non_dumpable() -> None:
    """No /proc/<pid>/mem or ptrace for another process of this uid: the mirror token lives in this process."""
    try:
        import ctypes
        ctypes.CDLL(None).prctl(4, 0, 0, 0, 0)    # PR_SET_DUMPABLE
    except Exception:
        pass


if __name__ == "__main__":
    _non_dumpable()
    init_state(DATA, os.environ.get("DJ_MIRROR_REMOTE", ""), os.environ.get("DJ_MIRROR_BRANCH", "main") or "main")
    threading.Thread(target=_first_boot, daemon=True).start()
    threading.Thread(target=mirror.loop, args=(STATE["mirror"], 30.0), daemon=True).start()
    # opened only after init_state has returned (migrations done); the station has its own connection
    STATE["station"] = station.Station(STATE["lib"], stationdb.open_db(DATA / "station.db"), hls.Hls(DATA / "hls"))
    STATE["station"].start()
    STATE["jobs"] = renderjobs.RenderJobs(STATE["lib"], DATA / "station.db", image_id=STATE["station"].rc.image_id,
                                          assets=STATE["station"].rc.assets)
    STATE["drafts"] = drafts.Drafts(STATE["lib"], DATA, STATE["jobs"], image_id=STATE["station"].rc.image_id,
                                    assets=STATE["station"].rc.assets)
    autoclear.attach(STATE["jobs"], STATE["lib"], log=lambda t: print(t, flush=True))   # off unless the operator turned it on
    STATE["jobs"].start()
    STATE["reverse"] = reverse_jobs.ReverseJobs(STATE["lib"], DATA / "station.db", DATA, render_jobs=STATE["jobs"],
                                                log=lambda t: print(t, flush=True))
    STATE["reverse"].start()
    # Autorender backfill: current revisions with no render, all of them, serially.
    threading.Thread(target=lambda: STATE["jobs"].backfill(log=lambda t: print(t, flush=True)), daemon=True).start()
    # The DJ agent: requests and chat are rows, one dispatcher sends them to the agent; its tools are served on
    # port 8081, which the edge proxy (8080 only) never forwards.
    STATE["requests"] = djrequests.Requests(DATA / "station.db", os.environ.get("DJ_AGENT_BASE", ""),
                                            os.environ.get("DJ_AGENT_API_KEY", ""), os.environ.get("DJ_AGENT_SLUG", "dj") or "dj")
    # The song editor's chat: its own table and dispatcher, the same one key (scoped to dj and dj-editor) held in memory only.
    STATE["editor"] = editor.EditorChat(DATA / "station.db", STATE["lib"], STATE["jobs"],
                                        library_api.cache_getter(lambda: STATE["station"]),
                                        os.environ.get("DJ_AGENT_BASE", ""), os.environ.get("DJ_AGENT_API_KEY", ""),
                                        os.environ.get("DJ_EDITOR_SLUG", "dj-editor") or "dj-editor")
    os.environ.pop("DJ_AGENT_API_KEY", None)    # held in the dispatchers only; no child process inherits it
    STATE["requests"].start()
    STATE["editor"].start()
    mcp_server.start(djtools.DjTools(STATE["lib"], STATE["station"], STATE["jobs"], STATE["requests"], STATE["reverse"]))
    # The editor's eight tools on their own port and gateway upstream: a station-less object, so queue/clear/delete cannot exist there.
    mcp_server.start(editortools.EditorTools(STATE["lib"], STATE["jobs"], STATE["editor"]), port=mcp_server.EDITOR_PORT,
                     thread_name="dj-editor-mcp", names=editortools.EDITOR_TOOLS, server_name="dj-editor",
                     instructions="Tools of the DJ song editor: read songs, save an edit as a new uncleared revision, render, read the operator's feedback.",
                     default_slug=editortools.SLUG)
    ThreadingHTTPServer(("0.0.0.0", 8080), Handler).serve_forever()
