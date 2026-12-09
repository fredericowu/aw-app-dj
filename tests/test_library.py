import json

import pytest

from dj import library, stationdb
from tests.conftest import AUTHOR, PROV, song_json


def test_create_add_clear_revoke(made):
    assert made.revisions("s1") == [1] and made.meta("s1")["current_revision"] == 1
    assert not made.is_cleared("s1", 1)                      # born uncleared
    made.clear("s1", 1, "frederico", "ok")
    assert made.is_cleared("s1", 1)
    made.revoke("s1", 1, "frederico")
    assert not made.is_cleared("s1", 1)
    made.clear("s1", 1, "frederico")
    info = made.add_revision("s1", song_json("s1"), {"song.py": b"print(2)\n"}, AUTHOR, PROV, note="v2")
    assert info["revision"] == 2 and info["parent"] == 1 and made.meta("s1")["current_revision"] == 2
    assert not made.is_cleared("s1", 2)                      # a new revision is not cleared
    assert made.is_cleared("s1", 1)                          # the old one still is, and still readable
    assert (made.revision_dir("s1", 1) / "song.py").read_bytes() == b"print(1)\n"


def test_editing_a_cleared_revision_clears_nothing(made):
    made.clear("s1", 1, "f")
    (made.revision_dir("s1", 1) / "song.py").write_bytes(b"evil()\n")
    assert not made.is_cleared("s1", 1)
    assert [v["ok"] for v in made.verify()] == [False]


def test_adding_a_file_or_editing_song_json_also_breaks_clearance(made):
    made.clear("s1", 1, "f")
    (made.revision_dir("s1", 1) / "extra.txt").write_text("x")
    assert not made.is_cleared("s1", 1)


def test_renders_json_is_not_part_of_the_hash(made):
    made.clear("s1", 1, "f")
    made.record_render("s1", 1, "fp", {"sha256": "x"})
    assert made.is_cleared("s1", 1) and made.renders("s1", 1) == {"fp": {"sha256": "x"}}


def test_revision_is_immutable_and_validated(made):
    with pytest.raises(library.LibraryError):
        made.create_song(song_json("s1"), {"song.py": b"x"}, AUTHOR, PROV)
    with pytest.raises(library.LibraryError):
        made.add_revision("s1", song_json("s1"), {"nope.py": b"x"}, AUTHOR, PROV)           # entry missing
    with pytest.raises(library.LibraryError):
        made.add_revision("s1", song_json("s1"), {"song.py": b"x"}, AUTHOR, {"kind": "stolen"})
    with pytest.raises(library.LibraryError):
        made.add_revision("s1", song_json("s1"), {"song.py": b"x", "../e": b"x"}, AUTHOR, PROV)
    with pytest.raises(library.LibraryError):
        library.check_slug("../x")
    assert made.revisions("s1") == [1]


def test_lineups_history_notes(made):
    made.add_revision("s1", song_json("s1"), {"song.py": b"2"}, AUTHOR, PROV)
    made.save_lineup("fri", "Friday", "frederico", [{"song_id": "s1", "revision": 1, "crossfade_s": 4}])
    assert made.load_lineup("fri")["entries"] == [{"song_id": "s1", "revision": 1, "crossfade_s": 4.0}]
    with pytest.raises(library.LibraryError):
        made.save_lineup("bad", "x", "y", [{"song_id": "s1", "revision": 9}])
    made.append_play("s1", 1, 1_700_000_000, 1_700_000_060, "queue")
    assert made.history()[0]["source"] == "queue" and (made.root / "history" / "2023-11.jsonl").is_file()
    made.save_note("night-1", "play more bells")
    assert made.read_note("night-1") == "play more bells"


def test_import_seed_is_idempotent_and_drops_the_old_flag(lib, tmp_path):
    d = tmp_path / "seed" / "s9"
    d.mkdir(parents=True)
    (d / "song.json").write_text(json.dumps({**song_json("s9"), "cleared_for_broadcast": False,
                                             "provenance": {"kind": "original", "created_by": {"agent_slug": "coder", "run_id": "r"}}}))
    (d / "song.py").write_text("x")
    assert lib.import_seed(d)["revision"] == 1
    assert lib.import_seed(d) is None
    assert "cleared_for_broadcast" not in json.loads((lib.revision_dir("s9", 1) / "song.json").read_text())
    assert lib.revision_info("s9", 1)["author"]["slug"] == "coder" and not lib.is_cleared("s9", 1)


def test_reindex_equals_after_deleting_station_db(made, tmp_path):
    made.add_revision("s1", song_json("s1"), {"song.py": b"2"}, AUTHOR, PROV)
    made.clear("s1", 2, "f")
    made.save_lineup("fri", "Friday", "f", [{"song_id": "s1", "revision": 2}])
    db = made.data / "station.db"
    c = stationdb.open_db(db)
    stationdb.reindex(c, made)
    before = stationdb.dump(c)
    assert before["revisions"] and before["clearance"] and before["lineups"]
    c.close()
    for f in made.data.glob("station.db*"):
        f.unlink()
    c2 = stationdb.open_db(db)
    assert stationdb.dump(c2)["songs"] == []
    stationdb.reindex(c2, made)
    assert stationdb.dump(c2) == before
    assert c2.execute("PRAGMA journal_mode").fetchone()[0] == "wal" and c2.execute("PRAGMA user_version").fetchone()[0] == len(stationdb.MIGRATIONS)
