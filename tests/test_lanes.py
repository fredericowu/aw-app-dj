"""Loop lanes written into a song's source (card 4455bf3b, slice S4): sonicpi live_loops and strudel consts."""
import difflib
from pathlib import Path

import pytest

from dj import httpapi, visual, visual_api
from tests.test_visual import _post

ROOT = Path(__file__).resolve().parent.parent
SP = '''use_bpm 96
define :lead do |n|
  play n
end
# drums: the pulse
live_loop :drums do
  sample :bd_haus
  # inner comment

  sleep 1
end

live_loop :bass, sync: :nothing do |i|
  use_synth :tb303
  play :a1
  sleep 0.5
end
live_loop :pad do
  play chord(:a3, :minor)
  sleep 4
end
'''
JS = '''// song
setcps(0.4)
const kick  = note("c1 ~ c1 ~").s("sine").gain(.8);
const hats = s("hh*8")
  .gain(.3)
  .pan(.6);
const hook = cat(
  note("e5 ~"),   // call
  note("c5 ~")
).s("triangle");
const bell = hook.add(note(12)).s("sine");
const pad = note("<a3 c4>").s("sawtooth"); const other = 1;
const bpm = 96
const str = "const fake = 1; // not a lane"
arrange([4, stack(kick, hats, hook, bell, pad)]).postgain(.9)
'''
CASES = {"sonicpi": ("song.rb", SP, ["drums", "bass", "pad"]), "strudel": ("song.js", JS, ["kick", "hats", "hook", "bell", "pad"])}


@pytest.mark.parametrize("engine", sorted(CASES))
def test_a_song_lists_exactly_its_lanes(engine):
    entry, text, names = CASES[engine]
    r = visual.lanes_inspect(engine, entry, text)
    assert r["supported"] and [l["name"] for l in r["lanes"]] == names and not any(l["muted"] for l in r["lanes"])


@pytest.mark.parametrize("engine", sorted(CASES))
@pytest.mark.parametrize("crlf", [False, True])
def test_mute_then_unmute_is_byte_identical_and_inspect_reads_the_code(engine, crlf):
    entry, text, names = CASES[engine]
    if crlf:
        text = text.replace("\n", "\r\n")
    for pick in (names[:1], names[1:3], names[:-1]):
        m = visual.lanes_transform(engine, entry, text, pick)
        assert m != text and [l["name"] for l in visual.lanes_inspect(engine, entry, m)["lanes"] if l["muted"]] == pick
        assert visual.lanes_transform(engine, entry, m, pick) == m                      # idempotent
        assert visual.lanes_transform(engine, entry, m, []) == text                     # byte for byte
    assert visual.lanes_transform(engine, entry, text, []) == text


def test_sonicpi_diff_is_only_the_muted_loops_lines():
    m = visual.lanes_transform("sonicpi", "s.rb", SP, ["bass"])
    old, new = SP.split("\n"), m.split("\n")
    i = old.index("live_loop :bass, sync: :nothing do |i|")
    assert new[:i] == old[:i] and new[i] == "# dj-lane-mute: bass"
    assert new[i + 1:i + 6] == ["# " + l for l in old[i:i + 5]] and new[i + 6:] == old[i + 5:]          # one marker line, five prefixed, rest untouched


def test_strudel_diff_is_the_marker_the_silence_line_and_the_renamed_declaration():
    m = visual.lanes_transform("strudel", "s.js", JS, ["kick"])
    d = [l for l in difflib.unified_diff(JS.split("\n"), m.split("\n"), lineterm="", n=0) if l[:1] in "+-" and l[:3] not in ("+++", "---")]
    assert d == ['-const kick  = note("c1 ~ c1 ~").s("sine").gain(.8);', '+// dj-lane-mute: kick', '+const kick = silence;',
                 '+const kick__muted  = note("c1 ~ c1 ~").s("sine").gain(.8);']
    assert visual.lanes_transform("strudel", "s.js", m, []) == JS


def test_strudel_multiline_chain_and_comment_are_one_statement():
    m = visual.lanes_transform("strudel", "s.js", JS, ["hats", "hook"])
    assert "const hats__muted = s(\"hh*8\")\n  .gain(.3)\n  .pan(.6);" in m and "const hook__muted = cat(" in m
    assert visual.lanes_transform("strudel", "s.js", m, []) == JS


def test_strudel_also_silences_lists_lanes_built_from_a_muted_one():
    m = visual.lanes_transform("strudel", "s.js", JS, ["hook"])
    r = {l["name"]: l for l in visual.lanes_inspect("strudel", "s.js", m)["lanes"]}
    assert r["hook"]["also_silences"] == ["bell"] and r["kick"]["also_silences"] == []
    m = visual.lanes_transform("strudel", "s.js", JS, ["kick"])
    assert all(l["also_silences"] == [] for l in visual.lanes_inspect("strudel", "s.js", m)["lanes"])


def test_solo_is_every_other_lane_muted():
    m = visual.lanes_transform("sonicpi", "s.rb", SP, ["drums", "pad"])
    assert [l["name"] for l in visual.lanes_inspect("sonicpi", "s.rb", m)["lanes"] if not l["muted"]] == ["bass"]
    with pytest.raises(visual.Unsupported, match="at least one lane"):
        visual.lanes_transform("sonicpi", "s.rb", SP, ["drums", "bass", "pad"])


@pytest.mark.parametrize("engine,entry", [("python", "s.py"), ("csound", "s.csd"), ("scsynth", "s.json"), ("tool", "t")])
def test_other_engines_say_why_they_have_no_lanes(engine, entry):
    r = visual.lanes_inspect(engine, entry, "x")
    assert r["supported"] is False and r["lanes"] == [] and r["reason"].endswith(".")
    with pytest.raises(visual.Unsupported):
        visual.lanes_transform(engine, entry, "x", [])


def test_refusals_name_the_lane_and_the_reason():
    bad = "live_loop :a do\n  sleep 1\n  end\nlive_loop :b do\n  sleep 1\nend\n"
    r = visual.lanes_inspect("sonicpi", "s.rb", bad)
    assert [(l["name"], l["toggle"]) for l in r["lanes"]] == [("a", False), ("b", True)] and "ambiguous" in r["lanes"][0]["reason"]
    with pytest.raises(visual.Unsupported, match="ambiguous"):
        visual.lanes_transform("sonicpi", "s.rb", bad, ["a"])
    with pytest.raises(visual.Unsupported, match="unknown lane"):
        visual.lanes_transform("sonicpi", "s.rb", SP, ["nope"])
    assert not visual.lanes_inspect("strudel", "s.js", "const x = (\n")["supported"]
    assert not visual.lanes_inspect("strudel", "s.js", "setcps(1)\n")["supported"]
    edited = visual.lanes_transform("strudel", "s.js", JS, ["kick"]).replace("const kick = silence;", "const kick = null;")
    k = next(l for l in visual.lanes_inspect("strudel", "s.js", edited)["lanes"] if l["name"] == "kick")
    assert k["toggle"] is False and k["reason"]


def test_a_lane_mute_does_not_break_the_band_mutes_and_back():
    m = visual.lanes_transform("sonicpi", "s.rb", SP, ["bass"])
    assert visual.inspect("sonicpi", "s.rb", m)["supported"]
    assert visual.lanes_transform("sonicpi", "s.rb", m, []) == SP


@pytest.mark.parametrize("song,engine", [("amber-static/song.rb", "sonicpi"), ("glass-tide/glass-tide.js", "strudel")])
def test_the_shipped_songs_roundtrip(song, engine):
    text = (ROOT / "songs" / song).read_text()
    names = [l["name"] for l in visual.lanes_inspect(engine, song, text)["lanes"]]
    assert len(names) >= 3
    assert visual.lanes_transform(engine, song, visual.lanes_transform(engine, song, text, names[:-1]), []) == text


def test_routes_need_a_person_and_answer_422_with_the_reason():
    r = httpapi.Router()
    visual_api.register(r)
    body = {"engine": "sonicpi", "entry": "s.rb", "text": SP, "muted": ["bass"]}
    assert _post(r, "/visual/lanes/transform", body, None)[0] == 403
    assert _post(r, "/visual/lanes/transform", body, "workspace-api-key")[0] == 403
    st, out = _post(r, "/visual/lanes/transform", body, "7")
    assert st == 200 and [l["name"] for l in out["lanes"] if l["muted"]] == ["bass"]
    st, out = _post(r, "/visual/lanes/inspect", {**body, "text": out["text"]}, "7")
    assert st == 200 and out["supported"]
    assert _post(r, "/visual/lanes/transform", {**body, "muted": ["zzz"]}, "7")[0] == 422
    st, out = _post(r, "/visual/lanes/inspect", {**body, "engine": "python"}, "7")
    assert st == 200 and out["supported"] is False


@pytest.mark.parametrize("fn", ['(n) => note(n).s("sawtooth")', 'n => note(n)', 'async (a, b) => note(a)', 'function (n) { return note(n) }'])
def test_a_function_valued_const_is_not_a_lane(fn):
    src = f'const lead = {fn};\nconst kick = s("bd");\nconst pad = s("pad");\n$: lead("c3")\n'
    assert [l["name"] for l in visual.lanes_inspect("strudel", "s.js", src)["lanes"]] == ["kick", "pad"]
    with pytest.raises(visual.Unsupported, match="unknown lane"):
        visual.lanes_transform("strudel", "s.js", src, ["lead"])
