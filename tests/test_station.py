import numpy as np
import pytest

from dj import library, rendercache, station, stationdb
from dj import mixer as mx
from tests.conftest import AUTHOR, IMAGE_ID, PROV, WavRender, song_json

SR = 44100


class Sink:
    """Stands in for the HLS encoder: counts frames, never needs ffmpeg."""
    def __init__(self, anchor=1_800_000_000.0):
        self.dir, self.frames, self._anchor, self._alive = None, 0, anchor, False
        self.start_number = 0

    def start(self):
        self._alive = True

    def alive(self):
        return self._alive

    def write(self, b):
        self.frames += len(b) // 4
        return True

    def anchor(self):
        return self._anchor

    def last_update(self):
        return None

    def stop(self):
        self._alive = False


@pytest.fixture
def env(tmp_path):
    lib = library.Library(tmp_path / "d")
    lib.init()
    conn = stationdb.open_db(tmp_path / "d" / "station.db")
    rc = rendercache.RenderCache(conn, lib, image_id=IMAGE_ID, render_fn=WavRender(25))
    return lib, conn, rc


def add(lib, rc, sid, clear=True, render=True):
    lib.create_song(song_json(sid), {"song.py": sid.encode()}, AUTHOR, PROV)
    if clear:
        lib.clear(sid, 1, "test")
    if render:
        assert rc.get_or_render(sid, 1)["path"]


def run(st, seconds, step=1.0):
    t = 0.0
    while t < seconds:
        st._now = getattr(st, "_now", 0.0) + step
        st.step(st._now)
        st.pump(int(step * SR))
        t += step


def test_standby_then_on_air_without_a_restart(env):
    lib, conn, rc = env
    st = station.Station(lib, conn, Sink(), rc=rc)
    run(st, 3)
    s = st.snapshot()
    assert s["state"] == "standby" and s["standby_reason"] and st.now_playing()["standby"]
    add(lib, rc, "a", clear=False)
    run(st, 12, 1.0)                                                       # uncleared: still standby
    assert st.snapshot()["state"] == "standby" and not st.entries
    lib.clear("a", 1, "test")
    run(st, 12)                                                            # refresh timer (5 s while idle) finds it
    s = st.snapshot()
    assert s["state"] == "on_air" and s["current"]["song_id"] == "a" and s["current"]["source"] == "fallback"


def test_nothing_cached_is_standby_and_uncleared_never_airs(env):
    lib, conn, rc = env
    add(lib, rc, "a", clear=False)
    add(lib, rc, "b", render=False)
    st = station.Station(lib, conn, Sink(), rc=rc)
    run(st, 20)
    assert st.snapshot()["state"] == "standby" and not st.entries


def test_rotation_is_least_recently_aired_first_and_tiles(env):
    lib, conn, rc = env
    for sid in ("a", "b", "c"):
        add(lib, rc, sid)
    st = station.Station(lib, conn, Sink(), rc=rc)
    run(st, 80)
    ids = [e["song_id"] for e in st.entries]
    assert ids[:3] == ["a", "b", "c"]
    es = st.now_playing()["entries"]
    for p, n in zip(es, es[1:]):                                           # no hole; 8 s overlap
        assert n["start"] <= p["end"] + 1e-6 and abs((p["end"] - n["start"]) - 8) < 0.01
    assert all(e["start"] >= 1_800_000_000.0 for e in es)


def test_pins_follow_the_wanted_set_and_survive_a_rescan(env):
    lib, conn, rc = env
    add(lib, rc, "a")
    st = station.Station(lib, conn, Sink(), rc=rc)
    st._refresh(0)
    pinned = lambda: [r["song_id"] for r in conn.execute("SELECT song_id FROM render_cache WHERE pinned=1")]
    assert pinned() == ["a"]
    rc.rescan()                                                            # zeroes every pin
    assert pinned() == []
    st._refresh(100)
    assert pinned() == ["a"]
    lib.revoke("a", 1, "test")
    st._refresh(200)
    assert pinned() == [] and st.rotation == []


def test_history_is_written_with_epoch_times_from_the_anchor(env):
    lib, conn, rc = env
    add(lib, rc, "a")
    st = station.Station(lib, conn, Sink(), rc=rc)
    run(st, 30)
    h = lib.history()
    assert len(h) == 1 and h[0]["song_id"] == "a" and h[0]["source"] == "fallback" and h[0]["ended_at"]


def test_aired_audio_is_released_but_the_timeline_keeps_its_times(env):
    lib, conn, rc = env
    add(lib, rc, "a")
    st = station.Station(lib, conn, Sink(), rc=rc)
    run(st, 40)
    first = st.entries[0]
    assert first["logged"] and first["placed"].pcm is None            # entries are kept for 10 min: they must not hold 10 MB each
    assert st._view(first)["end"] - st._view(first)["start"] == pytest.approx(25, abs=0.01)
