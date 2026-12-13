"""The app root redirects to the operator panel, keeping the gateway mount prefix (relative Location)."""
import pytest

from dj import ui
from dj.httpapi import Router


class Handler:
    def __init__(self, path):
        self.path, self.headers, self.sent, self.hdr = path, {}, None, {}
        self.wfile = type("W", (), {"write": lambda s, b: None})()

    def send_response(self, code):
        self.sent = code

    def send_header(self, k, v):
        self.hdr[k] = v

    def end_headers(self):
        pass


@pytest.mark.parametrize("method", ["GET", "HEAD"])
@pytest.mark.parametrize("path,loc", [("/api/apps/dj/", "panel/"), ("/api/apps/dj", "dj/panel/")])
def test_root_redirects_to_panel(path, loc, method):
    r = Router()
    ui.register(r)
    h = Handler(path)
    r.dispatch(h, method)
    assert h.sent == 301 and h.hdr["Location"] == loc


def test_panel_and_onair_untouched():
    r = Router()
    ui.register(r)
    for p in ("/panel", "/onair"):
        h = Handler("/api/apps/dj" + p)
        r.dispatch(h, "GET")
        assert h.sent == 301 and h.hdr["Location"] == "/api/apps/dj" + p + "/"


def test_redirect_does_not_break_static_serving(tmp_path):
    (tmp_path / "index.html").write_text("hi")
    r = Router()
    ui.register(r, tmp_path)
    h = Handler("/api/apps/dj/panel/")
    r.dispatch(h, "GET")
    assert h.sent == 200
