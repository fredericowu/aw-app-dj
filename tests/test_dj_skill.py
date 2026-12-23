"""The aw-dj skill: contributed to the workspace and readable by the DJ agent (no workspace access) through
get_music_reference(topic="aw-dj")."""
import json
from pathlib import Path

from dj import knowledge
from dj.djtools import Caller, DjTools

ROOT = Path(__file__).resolve().parent.parent
SKILL = ROOT / "skills" / "aw-dj" / "SKILL.md"


def test_manifest_contributes_the_skill():
    m = json.loads((ROOT / "aw-app.json").read_text())
    s = {x["id"]: x for x in m["contributes"]["skills"]}
    assert s["aw-dj"]["path"] == "skills/aw-dj/SKILL.md" and SKILL.is_file()
    assert SKILL.read_text().startswith("---\nname: aw-dj\ndescription: ")


def test_the_dj_can_read_it_with_no_new_tool():
    tools = DjTools(None, None, None, None)
    r = tools.get_music_reference(Caller(), "aw-dj")
    assert r["topic"] == "aw-dj" and r["text"] == SKILL.read_text()
    assert "Render checks (all must pass)" in r["sections"]
    sec = tools.get_music_reference(Caller(), "aw-dj", section="Sandbox limits")
    assert "1024 MB" in sec["text"] and "float32" in sec["text"]
    assert "aw-dj" in knowledge.topics()


def test_image_ships_it_and_the_prompt_points_at_it():
    assert "COPY skills /app/skills" in (ROOT / "container/Dockerfile").read_text()
    assert "!skills/**" in (ROOT / ".dockerignore").read_text().splitlines()
    assert 'get_music_reference(topic="aw-dj")' in (ROOT / "prompts/dj.md").read_text()


def test_skill_states_the_hard_rules():
    t = SKILL.read_text()
    for needle in ("cannot clear", "-16 LUFS", "1024 MB", "float32", "do not reuse the same presets", "render.submitted"):
        assert needle.lower() in t.lower(), needle


def helper_names(source):
    import re

    block = source.split("SAMPLED = {", 1)[1].split("\n}\n", 1)[0]
    names = re.findall(r'^    "([^"]+)": ', block, re.M)
    assert len(names) == 25
    return names


def test_synth_section_is_not_stale():
    t = SKILL.read_text()
    assert "PR #39" not in t and "Dexed program 0 only" not in t
    helper = (ROOT / "dj" / "dj_synth.py").read_text()
    for name in ("bass", "pluck", "string_pad", "brass_lead", "soft_keys"):
        assert f'"{name}"' in helper and name in t
    for name in helper_names(helper):
        assert name in t, name
        assert name in (ROOT / "knowledge" / "cookbook" / "python.md").read_text(), name
    assert "program=5" in t and "range(32)" in helper and "0-31" in t


ENGINE_SKILLS = ("python", "csound", "strudel", "scsynth", "sonicpi", "tool")


def test_every_engine_has_a_contributed_skill():
    m = json.loads((ROOT / "aw-app.json").read_text())
    s = {x["id"]: x for x in m["contributes"]["skills"]}
    for e in ENGINE_SKILLS:
        path = ROOT / "skills" / f"aw-dj-{e}" / "SKILL.md"
        assert s[f"aw-dj-{e}"]["path"] == f"skills/aw-dj-{e}/SKILL.md" and path.is_file(), e
        text = path.read_text()
        assert text.startswith(f"---\nname: aw-dj-{e}\ndescription: "), e
        for section in ("## Do", "## Don't", "## Pre-render checklist"):
            assert section in text, (e, section)
        assert len(text.splitlines()) <= 120, e


def test_the_dj_can_read_each_engine_skill_and_aw_dj_points_at_them():
    tools = DjTools(None, None, None, None)
    for e in ENGINE_SKILLS:
        r = tools.get_music_reference(Caller(), f"aw-dj-{e}")
        assert r["topic"] == f"aw-dj-{e}" and "Pre-render checklist" in r["sections"], e
        assert f"aw-dj-{e}" in knowledge.topics()
    main = SKILL.read_text()
    assert "FIRST" in main and 'get_music_reference(topic="aw-dj-<engine>")' in main
    for e in ENGINE_SKILLS:
        assert f"`aw-dj-{e}`" in main, e
    assert "aw-dj-<engine>" in (ROOT / "prompts/dj.md").read_text()
    assert "no_such_topic" == tools.get_music_reference(Caller(), "aw-dj-cobol").get("error")


def test_sonicpi_skill_keeps_the_measured_traps():
    t = (ROOT / "skills" / "aw-dj-sonicpi" / "SKILL.md").read_text()
    for needle in (":prophet", "note(:c4) + 12", "use_synth :bnoise", "sync", "Bisect"):
        assert needle in t, needle
