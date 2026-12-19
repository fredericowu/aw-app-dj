"""Every committed seed song is well formed (no engines needed)."""
import json
from pathlib import Path

import pytest

SONGS = sorted(p for p in (Path(__file__).resolve().parent.parent / "songs").iterdir() if p.is_dir())


def test_five_engines_one_song_each():
    assert sorted(json.loads((p / "song.json").read_text())["engine"] for p in SONGS) == ["csound", "python", "scsynth", "sonicpi", "strudel"]


@pytest.mark.parametrize("p", SONGS, ids=lambda p: p.name)
def test_song_json(p):
    s = json.loads((p / "song.json").read_text())
    assert s["id"] == p.name and (p / s["entry"]).is_file()
    assert "cleared_for_broadcast" not in s
    assert s["provenance"]["kind"] == "original" and "agent_slug" in s["provenance"]["created_by"]
    assert (s["bpm"], s["key"]) == (96, "A minor")
    assert len(s["hook"]) > 40


def test_hooks_are_distinct():
    hooks = [json.loads((p / "song.json").read_text())["hook"] for p in SONGS]
    assert len(set(hooks)) == len(hooks)
