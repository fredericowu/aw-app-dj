import json

import pytest

from dj import library, mirror, restore, stationdb
from tests.conftest import AUTHOR, IMAGE_ID, PROV, FakeRender, git, song_json


@pytest.fixture
def pushed(made, bare):
    made.add_revision("s1", song_json("s1"), {"song.py": b"print(2)\n"}, AUTHOR, PROV)
    made.create_song(song_json("s2"), {"song.py": b"print(3)\n"}, AUTHOR, PROV)
    made.clear("s1", 1, "f")                       # an old cleared revision, current is 2
    made.save_lineup("fri", "Friday", "f", [{"song_id": "s1", "revision": 1}])
    made.append_play("s1", 1, 1_700_000_000, None, "queue")
    made.save_note("n1", "note")
    conn = stationdb.open_db(made.data / "station.db")
    m = mirror.Mirror(made, conn, str(bare), "main")
    m.arm("tok")
    st = m.tick(force=True)
    assert st["state"] == "ok"
    return made, bare


def test_restore_drill(pushed, tmp_path):
    src, bare = pushed
    fr = FakeRender()
    rep = restore.restore(str(bare), "main", tmp_path / "clean", token="tok", image_id=IMAGE_ID, render_fn=fr)
    assert rep["ok"] and rep["source_hashes"]["verified"] == rep["source_hashes"]["total"] == 3
    assert rep["index"]["songs"] == 2 and rep["index"]["revisions"] == 3 and rep["index"]["lineups"] == 1
    rendered = {(s["song_id"], s["revision"]) for s in rep["songs"]}
    assert rendered == {("s1", 1), ("s1", 2), ("s2", 1)}        # current + every cleared revision
    assert all(s["passed"] for s in rep["songs"]) and fr.calls == 3
    lib2 = library.Library(tmp_path / "clean")
    assert lib2.marker()["station_id"] == src.marker()["station_id"]          # a restore keeps the station id
    assert lib2.read_note("n1") == "note" and lib2.is_cleared("s1", 1) and lib2.history()
    assert json.loads((tmp_path / "clean" / "restore-report.json").read_text())["ok"]
    assert (lib2.revision_dir("s1", 1) / "song.py").read_bytes() == (src.revision_dir("s1", 1) / "song.py").read_bytes()


def test_restore_compares_with_recorded_render(pushed, tmp_path):
    src, bare = pushed
    c = restore.rendercache.RenderCache(stationdb.open_db(src.data / "station.db"), src, image_id=IMAGE_ID, render_fn=FakeRender())
    c.get_or_render("s2", 1)
    src.save_note("n2", "force a commit")
    m = mirror.Mirror(src, c.conn, str(bare), "main")
    m.arm("t")
    assert m.tick(force=True)["state"] == "ok"
    ok = restore.restore(str(bare), "main", tmp_path / "a", image_id=IMAGE_ID, render_fn=FakeRender(jitter=0.04))
    row = [s for s in ok["songs"] if s["song_id"] == "s2"][0]
    assert row["within_tolerance"] and row["hash"] == "different"
    bad = restore.restore(str(bare), "main", tmp_path / "b", image_id=IMAGE_ID, render_fn=FakeRender(jitter=0.5))
    assert not bad["ok"] and not [s for s in bad["songs"] if s["song_id"] == "s2"][0]["within_tolerance"]


def test_refuses_non_empty_library(pushed, tmp_path):
    (tmp_path / "d" / "library").mkdir(parents=True)
    (tmp_path / "d" / "library" / "x").write_text("x")
    with pytest.raises(restore.RestoreError, match="not empty"):
        restore.restore(str(pushed[1]), "main", tmp_path / "d", rerender=False)


def test_detects_tampered_source_on_the_remote(pushed, tmp_path):
    _, bare = pushed
    w = tmp_path / "w"
    git(tmp_path, "clone", "-q", str(bare), str(w))
    (w / "songs" / "s2" / "revisions" / "0001" / "song.py").write_text("tampered")
    git(w, "commit", "-qam", "tamper")
    git(w, "push", "-q", "origin", "main")
    rep = restore.restore(str(bare), "main", tmp_path / "r", rerender=False)
    assert not rep["ok"] and rep["source_hashes"]["verified"] == 2 and rep["source_hashes"]["failed"][0]["song_id"] == "s2"


def test_rejects_foreign_repo_and_empty_remote(bare, tmp_path):
    with pytest.raises(restore.RestoreError, match="clone failed"):
        restore.restore(str(bare), "main", tmp_path / "e", rerender=False)           # empty remote
    w = tmp_path / "w"
    git(tmp_path, "clone", "-q", str(bare), str(w))
    (w / "README").write_text("not a library")
    git(w, "add", "-A")
    git(w, "commit", "-qm", "x")
    git(w, "push", "-q", "origin", "main")
    with pytest.raises(restore.RestoreError, match="not an Agents FM library"):
        restore.restore(str(bare), "main", tmp_path / "f", rerender=False)


def test_cli_reads_token_from_stdin_and_never_argv(pushed, tmp_path, monkeypatch, capsys):
    import io
    monkeypatch.setattr("sys.stdin", io.StringIO("tok\n"))
    rc = restore.main(["--remote", str(pushed[1]), "--data", str(tmp_path / "c"), "--token-stdin", "--no-render"])
    assert rc == 0 and json.loads(capsys.readouterr().out)["ok"]
