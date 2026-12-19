"""The DJ's music reference library (knowledge/): structure, index, links, snippets and the get_music_reference tool.

The snippets' audio is checked separately, inside the image (tools/render_snippets.py, CI image job): this file runs
without the engines.
"""
import re
from pathlib import Path
from urllib.parse import urlparse

import pytest

from dj import djtools, knowledge
from dj.djtools import Caller, DjTools

ROOT = Path(__file__).resolve().parent.parent
K = ROOT / "knowledge"
STYLE_SECTIONS = ["Tempo and swing", "Keys and modes", "Drums", "Bass", "Harmony", "Lead and hook", "Pads and texture",
                  "FX and transitions", "Arrangement", "Mix notes", "Common mistakes", "Engine notes", "Sources"]
STYLES = ["deep-house", "melodic-house", "nu-disco", "dark-techno-pop", "afro-house", "boom-bap", "trap",
          "lofi-hip-hop", "g-funk", "ambient", "chillout"]
ENGINES = {"strudel": ".js", "python": ".py", "csound": ".csd", "scsynth": ".py", "sonicpi": ".rb"}
COOK_TOPICS = ["drums", "bass", "keys", "leads", "textures", "fx", "mix"]
MAX_LINES = 300
URL = re.compile(r"https?://[^\s)>\]`|]+")
ORIGINALITY = "Every song must be original"


def files():
    return sorted(p for p in K.rglob("*") if p.is_file())


def body(text, name):
    return knowledge.section_text(text, name)


def test_every_style_has_a_note_and_a_reference_list():
    assert sorted(p.stem for p in (K / "styles").glob("*.md")) == sorted(STYLES)
    assert sorted(p.stem for p in (K / "references").glob("*.md")) == sorted(STYLES + ["general"])


@pytest.mark.parametrize("style", STYLES)
def test_style_note_has_every_required_section_in_order_and_non_empty(style):
    text = (K / "styles" / f"{style}.md").read_text()
    assert text.startswith("# ")
    got = knowledge.sections(text)
    assert got == STYLE_SECTIONS, f"{style}: {got}"
    for name in STYLE_SECTIONS:
        content = body(text, name).split("\n", 1)[1].strip()
        assert len(content) > 40, f"{style}: section {name} is empty"


@pytest.mark.parametrize("style", STYLES)
def test_style_drum_grids_are_16_steps_in_the_legend_notation(style):
    text = (K / "styles" / f"{style}.md").read_text()
    grids = 0
    for block in re.findall(r"```[a-z]*\n(.*?)```", body(text, "Drums"), re.S):
        rows = [r.split() for r in block.strip().splitlines() if r.strip()]
        if not rows or rows[0][0] != "step":
            continue
        grids += 1
        assert rows[0][1:] == [str(i) for i in range(1, 17)], f"{style}: header {rows[0]}"
        for r in rows[1:]:
            assert len(r) == 17, f"{style}: row {r[0]} has {len(r) - 1} cells"
            assert set(r[1:]) <= set("Xxgo."), f"{style}: row {r[0]} uses {set(r[1:]) - set('Xxgo.')}"
    assert grids >= 1, f"{style}: no 16-step grid"


@pytest.mark.parametrize("style", STYLES)
def test_style_sources_cite_opened_urls_with_a_check_date(style):
    src = body((K / "styles" / f"{style}.md").read_text(), "Sources")
    assert len(set(URL.findall(src))) >= 3, style
    assert re.search(r"Checked: \d{4}-\d{2}-\d{2}", src), style


@pytest.mark.parametrize("style", STYLES)
def test_reference_list_carries_the_originality_rule_tracks_and_reading(style):
    text = (K / "references" / f"{style}.md").read_text()
    assert ORIGINALITY in text and "never name or imitate an artist" in text
    assert knowledge.sections(text) == ["Tracks to study", "Reading"]
    tracks = [l for l in body(text, "Tracks to study").splitlines() if l.startswith("|") and not set(l) <= set("|-: ")]
    assert len(tracks) - 1 >= 6, f"{style}: {len(tracks) - 1} tracks"       # minus the header row
    assert URL.search(body(text, "Reading")) and "Checked: " in body(text, "Reading")


def test_the_index_states_the_rule_and_lists_every_file():
    idx = " ".join((K / "INDEX.md").read_text().split())
    assert "Originality: every song is original" in idx and "never copy a melody" in idx
    for p in files():
        if p.name == "INDEX.md":
            continue
        rel = p.relative_to(K).as_posix()
        topic = rel[:-3] if rel.endswith(".md") else rel
        assert topic in idx, f"INDEX.md does not list {topic}"


def test_every_file_is_small_enough_to_load_cheaply():
    for p in files():
        assert len(p.read_text().splitlines()) < MAX_LINES, p


def test_links_and_urls_are_well_formed():
    for p in files():
        if p.suffix != ".md":
            continue
        text = p.read_text()
        for target in re.findall(r"\]\(([^)]+)\)", text):
            if target.startswith(("http://", "https://")):
                continue
            assert (p.parent / target).exists(), f"{p.name}: broken relative link {target}"
        for u in URL.findall(text):
            parsed = urlparse(u.rstrip(".,;"))
            assert parsed.scheme in ("http", "https") and "." in parsed.netloc and " " not in u, f"{p.name}: {u}"


def test_cookbooks_cover_every_topic_and_reference_only_existing_snippets():
    snippets = {p.relative_to(K).as_posix() for p in (K / "snippets").rglob("*") if p.is_file()}
    assert len(snippets) == len(ENGINES) * 6
    referenced = set()
    for engine, suf in ENGINES.items():
        text = (K / "cookbook" / f"{engine}.md").read_text()
        heads = knowledge.sections(text)
        assert {"Engine contract", "Gotchas", *COOK_TOPICS} <= set(heads), f"{engine}: {heads}"
        refs = set(re.findall(r"snippets/[a-z]+/[a-z]+\.(?:js|py|csd|rb)", text))
        for r in refs:
            assert r in snippets, f"cookbook/{engine} names a missing snippet {r}"
            assert r.startswith(f"snippets/{engine}/") and r.endswith(suf)
        referenced |= refs
    assert referenced == snippets, f"snippets no cookbook points at: {snippets - referenced}"


def test_snippets_follow_their_engine_contract():
    for p in (K / "snippets" / "python").glob("*.py"):
        s = p.read_text()
        assert "--out" in s and "--soundfont" in s and "--seed" in s, p
    for p in (K / "snippets" / "scsynth").glob("*.py"):
        s = p.read_text()
        assert "--out" in s and "/d_recv" in s and "def write" in s, p
    for p in (K / "snippets" / "sonicpi").glob("*.rb"):
        s = p.read_text()
        assert "use_bpm" in s and "live_loop" in s and re.search(r"@render seconds=\d+", s), p
    for p in (K / "snippets" / "csound").glob("*.csd"):
        s = p.read_text()
        assert "<CsoundSynthesizer>" in s and "0dbfs = 1" in s and "nchnls = 2" in s, p
    for p in (K / "snippets" / "strudel").glob("*.js"):
        assert re.search(r"@render seconds=\d+ cps=[\d.]+", p.read_text()), p


# -- the tool -----------------------------------------------------------------------------------------------------
@pytest.fixture
def tools():
    return DjTools(None, None, None, None)


def test_the_tool_is_exposed_and_allowed_in_the_dj_profile():
    import json
    assert "get_music_reference" in djtools.TOOLS
    m = json.loads((ROOT / "aw-app.json").read_text())
    assert "get_music_reference" in m["contributes"]["mcp"]["profiles"]["dj"]["tools_allow"]
    assert "COPY knowledge /app/knowledge" in (ROOT / "container/Dockerfile").read_text()
    # .dockerignore drops *.md from the build context; without this line the notes never reach the image
    assert "!knowledge/**" in (ROOT / ".dockerignore").read_text().splitlines()


def test_no_topic_returns_the_index(tools):
    r = tools.get_music_reference(Caller())
    assert r["topic"] == "INDEX" and "Originality" in r["text"] and "Rules" in r["sections"]


def test_a_style_by_bare_name_path_or_section(tools):
    a = tools.get_music_reference(Caller(), "deep-house")
    b = tools.get_music_reference(Caller(), "styles/deep-house")
    assert a["topic"] == b["topic"] == "styles/deep-house" and a["text"] == b["text"]
    d = tools.get_music_reference(Caller(), "styles/trap", section="drums")
    assert d["text"].startswith("## Drums") and "## Bass" not in d["text"]


def test_a_cookbook_section_and_a_snippet(tools):
    c = tools.get_music_reference(Caller(), "cookbook/strudel", section="Gotchas")
    assert "duckorbit" in c["text"]
    s = tools.get_music_reference(Caller(), "snippets/csound/drums.csd")
    assert s["topic"] == "snippets/csound/drums.csd" and "<CsoundSynthesizer>" in s["text"]


@pytest.mark.parametrize("bad", ["../aw-app.json", "styles/../../dj/djtools", "/etc/passwd", "snippets/%2e%2e/x",
                                 "styles/deep-house/../../../README", "a" * 300])
def test_nothing_outside_the_library_can_be_read(tools, bad):
    r = tools.get_music_reference(Caller(), bad)
    assert r["error"] in ("bad_topic", "no_such_topic") and "text" not in r
    with pytest.raises((knowledge.KnowledgeError, FileNotFoundError)):
        knowledge.resolve(bad)


def test_unknown_topic_and_section_say_what_exists(tools):
    r = tools.get_music_reference(Caller(), "polka")
    assert r["error"] == "no_such_topic" and "styles/deep-house" in r["topics"]
    r = tools.get_music_reference(Caller(), "styles/ambient", section="Solos")
    assert r["error"] == "no_such_section" and "Drums" in r["sections"]


def test_the_prompt_makes_the_library_an_always_on_step():
    text = (ROOT / "prompts/dj.md").read_text()
    assert "Before every new song or revision, use the music reference library (always)" in text
    assert 'get_music_reference(topic="styles/<style>")' in text and 'get_music_reference(topic="cookbook/<engine>")' in text
    assert "Write the beat spec before the code" in text
    assert "never name or imitate an artist or track in a title or note" in text
