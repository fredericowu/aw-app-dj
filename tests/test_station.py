import random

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
    assert sorted(ids[:3]) == ["a", "b", "c"]                            # each airs once before any repeats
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


# -- fallback variety (card 4345bf3b-8188): a fixed least-recently-aired loop replayed the same 24-track
# sequence every ~38 minutes, with same-title variants (Sub Pressure x2, five Glass Tide cuts) back to back.

LIVE = {                                                   # the installed station's rotation on 2026-12-12
    "copper-wire": "Copper Wire", "copper-wire-x-dotted-lanterns": "Copper Wire x Dotted Lanterns",
    "daftpunk-inspired-chrome-parquet": "Chrome Parquet Hours", "dotted-lanterns": "Dotted Lanterns",
    "glass-tide": "Glass Tide", "glass-tide-tape-090": "Glass Tide (tape slow 0.9)",
    "glass-tide-x-neon-rain": "Glass Tide x Neon Rain",
    "glass-tide-x-neon-rain-autogain": "Glass Tide x Neon Rain (auto-gain proof)",
    "glass-tide-x-neon-rain-loud-test": "Glass Tide x Neon Rain (loud test)",
    "glass-tide-x-neon-rain-v2": "Glass Tide x Neon Rain", "guetta-inspired-neon-afterglow": "Neon Afterglow Anthem",
    "lanterns-over-the-fjord": "Lanterns Over the Fjord", "low-tide-circuit": "Low Tide Circuit",
    "neon-rain": "Neon Rain", "night-train-over-the-water": "Night Train Over the Water",
    "skyline-ignition-tiesto-inspired": "Skyline Ignition", "slow-rain-study": "Slow Rain Study",
    "slow-rain-study-tape-070-v2": "Slow Rain Study (tape 0.7)", "slow-rain-study-tape-085-v2": "Slow Rain Study (tape 0.85)",
    "slow-rain-study-tape-mashup": "Slow Rain Study Tape Mashup", "sol-de-barro-alok-inspired": "Sol de Barro",
    "still-water-bells": "Still Water Bells", "sub-pressure": "Sub Pressure", "sub-pressure-2": "Sub Pressure",
    "walker-inspired-midnight-static-bloom": "Midnight Static Bloom",
}


def picks(env, titles, n, seed=1):
    """Drive the fallback choice alone: n picks, each recorded as aired the way _commit records it."""
    st = titled(env, titles, seed)
    out = []
    for _ in range(n):
        k = st._fallback_order()[0]
        air(st, k[0])
        out.append(k[0])
    return out


def titled(env, titles, seed=1):
    """A station whose rotation is these songs, created in the library with these titles (not rendered)."""
    lib, conn, rc = env
    for sid, t in titles.items():
        if lib.meta(sid) is None:
            lib.create_song(song_json(sid, title=t), {"song.py": sid.encode()}, AUTHOR, PROV)
    st = station.Station(lib, conn, Sink(), rc=rc, rng=random.Random(seed))
    st.rotation = [(sid, 1) for sid in titles]
    return st


def air(st, sid):
    """Record a play the way _commit does."""
    st._n_air += 1
    st._air_seq[(sid, 1)] = st._n_air
    st._recent.append(sid)


def test_title_families_fold_variants_and_split_mashups():
    f = station.title_families
    assert f("Sub Pressure", "sub-pressure") == f("Sub Pressure", "sub-pressure-2") == {"sub pressure"}
    assert f("Slow Rain Study (tape 0.7)", "x") == f("Slow Rain Study Tape Mashup", "y") == {"slow rain study"}
    assert f("Glass Tide x Neon Rain (loud test)", "x") == {"glass tide", "neon rain"}
    assert f("Night Train Over the Water", "x") == {"night train over the water"}
    assert f(None, "only-an-id") == {"only an id"}


def test_a_track_waits_for_at_least_half_the_rotation(env):
    seq = picks(env, LIVE, 400)
    half = len(LIVE) // 2
    last: dict[str, int] = {}
    for i, sid in enumerate(seq):
        if sid in last:
            assert i - last[sid] > half, f"{sid} back after {i - last[sid]} plays"
        last[sid] = i
    assert set(seq) == set(LIVE)                                          # and every track still airs


def test_same_family_never_airs_back_to_back(env):
    seq = picks(env, LIVE, 400)
    fam = {sid: station.title_families(t, sid) for sid, t in LIVE.items()}
    for a, b in zip(seq, seq[1:]):
        assert not (fam[a] & fam[b]), f"{a} then {b}"


def test_the_order_is_not_a_fixed_loop(env):
    seq = picks(env, LIVE, 3 * len(LIVE))
    n = len(LIVE)
    assert seq[:n] != seq[n:2 * n] and seq[n:2 * n] != seq[2 * n:]


def test_a_two_track_rotation_alternates_and_one_track_repeats(env):
    assert picks(env, {"a": "A", "b": "A"}, 6) in (["a", "b"] * 3, ["b", "a"] * 3)   # same family: relaxed, still alternates
    assert picks(env, {"a": "A"}, 3) == ["a"] * 3


def test_a_cache_miss_on_the_draw_falls_to_another_fresh_family_first(env):
    lib, conn, rc = env
    titles = {"a-glass": "Glass Tide (tape)", "c": "Copper Wire", "n": "Neon Rain", "x": "X", "y": "Y", "g1": "Glass Tide"}
    st = titled(env, titles)
    for sid in ("x", "y", "g1"):                                          # Glass Tide aired last
        air(st, sid)
    st.lib.is_cleared = lambda s, r: True
    st.rng = type("R", (), {"choice": staticmethod(lambda seq: ("n", 1))})()   # the draw lands on n ...
    st.rc.lookup = lambda s, r: None if s == "n" else {"path": f"/{s}.wav"}    # ... whose render is gone
    item = st._next_item()
    assert item[0] == "fallback" and item[2] == "c"                       # not the same-family a-glass


def test_the_avoided_families_are_the_last_three_plays_counting_repeats(env):
    lib, conn, rc = env
    titles = {"o1": "Older", "o2": "Older (v2)", "r1": "Recent", "r2": "Recent (v2)"}
    titled(env, titles)
    for i, sid in enumerate(("o1", "r1", "r1", "r1")):                    # seeded from playback history
        lib.append_play(sid, 1, 1_800_000_000.0 + 60 * i, 1_800_000_060.0 + 60 * i, "fallback")
    for seed in range(20):
        st = titled(env, titles, seed)
        assert st._fallback_order()[0] == ("o2", 1), seed                 # Older is outside the last three plays


def test_a_retitled_revision_changes_the_family(env):
    lib, conn, rc = env
    st = titled(env, {"t": "Old Title"})
    assert st._families("t") == {"old title"}
    lib.add_revision("t", song_json("t", title="Glass Tide"), {"song.py": b"r2"}, AUTHOR, PROV)
    assert st._families("t") == {"glass tide"}


# -- taste-weighted fallback (card 4455bf3b): liked airs more, nothing is removed ------------------------------
TASTE = {"aa": "Alpha", "bb": "Bravo", "cc": "Charlie", "dd": "Delta", "ee": "Echo", "ff": "Foxtrot"}


def _taste_station(env, seed=1):
    st = titled(env, TASTE, seed)
    return st


def test_taste_weights_from_stars_and_whole_revision_votes(env):
    lib = env[0]
    st = _taste_station(env)
    lib.rate("aa", 1, "user:x", 5)
    lib.rate("bb", 1, "user:x", 1)
    lib.rate("cc", 1, "user:x", 3)
    lib.feedback_append("dd", 1, "user:x", "like")
    lib.feedback_append("ee", 1, "user:x", "dislike")
    lib.feedback_append("ff", 1, "user:x", "like", element="bass")          # an element label does not count
    w = st._taste_weights(st.rotation)
    assert w[("aa", 1)] == 2.0 and w[("bb", 1)] == 0.5 and w[("cc", 1)] == 1.25
    assert w[("dd", 1)] == 1.25 and w[("ee", 1)] == 0.75 and ("ff", 1) not in w


def test_one_vote_per_person_and_retraction(env):
    lib = env[0]
    st = _taste_station(env)
    for _ in range(3):                                                       # repeated clicks do not stack
        lib.feedback_append("aa", 1, "user:x", "like")
    assert st._taste_weights(st.rotation)[("aa", 1)] == 1.25
    lib.feedback_append("aa", 1, "user:x", "dislike")                        # latest verdict wins
    assert st._taste_weights(st.rotation)[("aa", 1)] == 0.75
    lab = lib.feedback_append("bb", 1, "user:x", "like")
    lib.feedback_retract("bb", lab["id"], "user:x")
    assert ("bb", 1) not in st._taste_weights(st.rotation)
    lib.feedback_append("cc", 1, "user:x", "like")
    lib.feedback_append("cc", 1, "user:y", "like")
    lib.rate("cc", 1, "user:x", 5)
    assert st._taste_weights(st.rotation)[("cc", 1)] == 2.0                  # clamped


def test_weighting_skews_the_draw_and_nothing_starves(env):
    lib = env[0]
    big = {**TASTE, **{f"s{i}": f"Song {chr(97 + i)}{i}" for i in range(10)}}   # a rotation of 16, closer to the live one
    st = titled(env, big, 1)
    loved, hated = ["aa", "bb", "cc", "dd"], ["ee", "ff", "s0", "s1"]
    for sid in loved:
        lib.rate(sid, 1, "user:x", 5)
    for sid in hated:
        lib.rate(sid, 1, "user:x", 1)
    st._weights = st._taste_weights(st.rotation)
    seq = []
    for _ in range(4000):
        k = st._fallback_order()[0]
        air(st, k[0])
        seq.append(k[0])
    n_loved, n_hated = sum(seq.count(s) for s in loved), sum(seq.count(s) for s in hated)
    assert n_loved > n_hated * 1.05            # modest by design: the half-rotation wait and the overdue rule bound the skew
    assert set(seq) == set(big)                                            # the disliked one still airs
    last: dict[str, int] = {}
    for i, sid in enumerate(seq):
        if sid in last:
            assert i - last[sid] <= len(big) * 2, f"{sid} starved for {i - last[sid]}"
        last[sid] = i


def test_overdue_revision_is_picked_first(env):
    st = _taste_station(env)
    st._weights = {("aa", 1): 2.0, ("bb", 1): 0.5}
    for sid in ("aa", "cc", "dd", "ee", "ff"):                               # bb never airs
        air(st, sid)
    for _ in range(2):
        for sid in ("aa", "cc", "dd", "ee", "ff"):
            air(st, sid)
    assert st._fallback_order()[0] == ("bb", 1)


def test_equal_weights_draw_is_the_unweighted_one(env):
    a, b = _taste_station(env, seed=7), _taste_station(env, seed=7)
    b._weights = {("aa", 1): 1.0}
    for _ in range(50):
        ka, kb = a._fallback_order()[0], b._fallback_order()[0]
        assert ka == kb
        air(a, ka[0]); air(b, kb[0])
