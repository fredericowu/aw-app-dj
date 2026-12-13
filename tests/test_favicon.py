"""Favicon for the DJ web surface: served at the mount root, linked mount-relative from the panel and onair pages."""
import re
import threading
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from dj import ui
from dj.httpapi import Router

UI = Path(__file__).resolve().parent.parent / "container" / "ui"
TYPES = {"favicon.ico": "image/x-icon", "favicon.svg": "image/svg+xml", "favicon-32.png": "image/png",
         "apple-touch-icon.png": "image/png"}


def test_pages_link_the_icons_mount_relative():
    for page in (UI / "index.html", UI / "onair" / "index.html"):
        html = page.read_text()
        assert '<link rel="icon" href="../favicon.svg" type="image/svg+xml">' in html, page
        assert 'href="../apple-touch-icon.png"' in html and 'href="../favicon-32.png"' in html, page
        assert not re.search(r'href="/', html), page          # never root-absolute: the mount prefix would be lost


def test_icon_files_exist_with_the_right_shape():
    assert (UI / "favicon.ico").read_bytes()[:4] == b"\x00\x00\x01\x00"
    png = (UI / "apple-touch-icon.png").read_bytes()
    assert png[:8] == b"\x89PNG\r\n\x1a\n" and int.from_bytes(png[16:20], "big") == 180
    assert int.from_bytes((UI / "favicon-32.png").read_bytes()[16:20], "big") == 32
    assert "<svg" in (UI / "favicon.svg").read_text()


def test_icons_served_at_the_mount_root():
    r = Router()
    ui.register(r, UI)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), type("H", (BaseHTTPRequestHandler,), {
        "do_GET": lambda self: r.dispatch(self, "GET"), "log_message": lambda *a: None}))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_port}/api/apps/dj"
    try:
        for name, ctype in TYPES.items():
            with urllib.request.urlopen(base + "/" + name) as x:
                assert x.status == 200 and x.headers["Content-Type"] == ctype and x.read() == (UI / name).read_bytes()
        try:
            urllib.request.urlopen(base + "/favicon.png")
        except urllib.error.HTTPError as e:
            assert e.code == 404
    finally:
        srv.shutdown()
