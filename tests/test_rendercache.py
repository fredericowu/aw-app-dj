import pytest

from dj import rendercache, stationdb
from tests.conftest import AUTHOR, IMAGE_ID, PROV, FakeRender, song_json


@pytest.fixture
def cache(made):
    conn = stationdb.open_db(made.data / "station.db")
    fr = FakeRender()
    return rendercache.RenderCache(conn, made, image_id=IMAGE_ID, max_mb=100, render_fn=fr), fr


def test_second_get_is_a_hit_with_no_engine(cache):
    c, fr = cache
    a = c.get_or_render("s1", 1)
    b = c.get_or_render("s1", 1)
    assert (a["hit"], b["hit"], fr.calls) == (False, True, 1)
    rec = c.lib.renders("s1", 1)[IMAGE_ID["fingerprint"]]
    assert rec["sha256"] == a["report"]["sha256"] and rec["image_digest"] is None and rec["git_sha"] == "t"


def test_corrupted_file_is_a_miss(cache):
    c, fr = cache
    p = c.get_or_render("s1", 1)["path"]
    p.write_bytes(b"corrupt")
    again = c.get_or_render("s1", 1)
    assert not again["hit"] and fr.calls == 2 and again["path"].read_bytes() != b"corrupt"


def test_fingerprint_change_misses(cache, made):
    c, fr = cache
    c.get_or_render("s1", 1)
    other = rendercache.RenderCache(c.conn, made, image_id={**IMAGE_ID, "fingerprint": "cd" * 8}, render_fn=fr)
    assert not other.get_or_render("s1", 1)["hit"]
    assert [r["fingerprint"] for r in c.conn.execute("SELECT fingerprint FROM render_cache")] == ["cd" * 8]   # stale one evicted


def test_edited_source_misses(cache, made):
    c, fr = cache
    c.get_or_render("s1", 1)
    (made.revision_dir("s1", 1) / "song.py").write_bytes(b"changed")
    assert not c.get_or_render("s1", 1)["hit"]


def test_failed_render_is_not_cached(made):
    conn = stationdb.open_db(made.data / "station.db")
    c = rendercache.RenderCache(conn, made, image_id=IMAGE_ID, render_fn=FakeRender(ok=False))
    r = c.get_or_render("s1", 1)
    assert r["path"] is None and conn.execute("SELECT COUNT(*) FROM render_cache").fetchone()[0] == 0
    assert not list((made.data / "renders").rglob("*.wav"))


def test_eviction_keeps_cap_and_never_removes_pinned(made):
    for i in range(2, 6):
        made.create_song(song_json(f"s{i}"), {"song.py": b"print(%d)" % i}, AUTHOR, PROV)
    conn = stationdb.open_db(made.data / "station.db")
    fr = FakeRender()
    c = rendercache.RenderCache(conn, made, image_id=IMAGE_ID, render_fn=fr)
    c.get_or_render("s1", 1)
    size = c.total_bytes()
    c.max_bytes = int(size * 2.5)               # room for two files
    c.pin("s1", 1)
    for i in range(2, 6):
        c.get_or_render(f"s{i}", 1)
        assert c.total_bytes() <= c.max_bytes
    left = {r["song_id"] for r in conn.execute("SELECT song_id FROM render_cache")}
    assert "s1" in left and len(left) == 2 and "s5" in left
    c.unpin("s1", 1)
    c.max_bytes = int(size * 1.5)
    c.evict()
    assert c.total_bytes() <= c.max_bytes and conn.execute("SELECT COUNT(*) FROM render_cache").fetchone()[0] == 1


def test_rescan_rebuilds_index_after_losing_station_db(cache, made):
    c, fr = cache
    c.get_or_render("s1", 1)
    before = [tuple(r)[:9] for r in c.conn.execute("SELECT * FROM render_cache")]
    c.conn.execute("DELETE FROM render_cache")
    assert c.rescan() == 1
    assert [tuple(r)[:9] for r in c.conn.execute("SELECT * FROM render_cache")] == before
    assert c.get_or_render("s1", 1)["hit"] and fr.calls == 1


def test_image_id_missing_file(tmp_path):
    assert rendercache.load_image_id(tmp_path / "nope.json")["fingerprint"] == "unknown"
    p = tmp_path / "id.json"
    p.write_text('{"git_sha":"g","toolchain_sha256":"%s"}' % ("f" * 64))
    assert rendercache.load_image_id(p)["fingerprint"] == "f" * 16


def test_fresh_render_survives_when_stale_pinned_rows_fill_the_cap(made):
    """Stale-toolchain pinned rows used to fill the cap, so each new render was evicted the moment it landed."""
    old = {**IMAGE_ID, "fingerprint": "cd" * 8}
    conn = stationdb.open_db(made.data / "station.db")
    oc = rendercache.RenderCache(conn, made, image_id=old, render_fn=FakeRender())
    oc.get_or_render("s1", 1)
    oc.pin("s1", 1)
    c = rendercache.RenderCache(conn, made, image_id=IMAGE_ID, render_fn=FakeRender())
    c.max_bytes = oc.total_bytes() + 1          # stale row alone is just under the cap; any new file pushes it over
    made.create_song(song_json("s2"), {"song.py": b"print(2)"}, AUTHOR, PROV)
    got = c.get_or_render("s2", 1)
    assert got["path"] is not None and got["path"].is_file()
    assert c.lookup("s2", 1) is not None                       # still cached: the next station lookup hits
    assert [r["song_id"] for r in conn.execute("SELECT song_id FROM render_cache")] == ["s2"]   # the stale pinned row made room


def test_evict_keeps_the_fresh_row_even_when_nothing_else_can_go(cache):
    c, _ = cache
    c.max_bytes = 1                              # smaller than any render
    c.get_or_render("s1", 1)
    assert c.lookup("s1", 1) is not None


def test_cleared_revision_is_rendered_grandfathered_and_uncleared_is_not(made):
    conn = stationdb.open_db(made.data / "station.db")
    fr = FakeRender()
    c = rendercache.RenderCache(conn, made, image_id=IMAGE_ID, render_fn=fr)
    c.get_or_render("s1", 1)
    assert "grandfathered" not in fr.kw
    made.clear("s1", 1, "user:t")
    c.fingerprint = "otherfingerprint0"          # a new toolchain: the cleared revision has to render again
    c.get_or_render("s1", 1)
    assert fr.kw == {"grandfathered": True}
