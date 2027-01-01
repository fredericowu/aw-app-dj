"""dj.reverse.codegen: the generated song follows the source's section energy (card 4485bf3b: a flat draft, 0.95 dB spread)."""
import ast
import json

from dj.reverse import codegen


def _analysis(bar_db, sections, bars=12):
    return {"bpm": 120.0, "n_bars": bars, "key": "A minor", "downbeat_s": 0.0, "chords": ["Am"] * bars, "chord_roots": [9] * bars,
            "bass_roots": [9] * (4 * bars), "section_starts": sections, "melody": [],
            "drums": {"bars_on": [True] * bars, "kick": [1] + [0] * 15, "snare": [0] * 16, "hat": [0] * 16}, "bar_energy_db": bar_db}


LOUDNESS = [-30.0] * 4 + [-18.0] * 4 + [-24.0] * 4


def test_sections_map_to_levels_between_quietest_and_loudest():
    p = codegen.plan(_analysis(LOUDNESS, [0, 4, 8]))
    assert p["energy"] == [0.0] * 4 + [1.0] * 4 + [0.5] * 4
    assert p["sections"] == [0, 4, 8]


def test_levels_are_per_section_not_per_bar():
    db = [-30.0, -29.0, -31.0, -30.0] + [-18.0, -17.0, -19.0, -18.0] + [-24.0] * 4
    assert codegen.plan(_analysis(db, [0, 4, 8]))["energy"] == [0.0] * 4 + [1.0] * 4 + [0.5] * 4


def test_no_bar_levels_or_a_flat_source_keeps_the_song_at_full_level():
    assert codegen.plan(_analysis(None, [0, 4, 8]))["energy"] == []
    assert codegen.plan(_analysis([-20.0] * 12, [0, 4, 8]))["energy"] == []
    assert codegen.plan(_analysis([-20.0] * 4 + [-19.5] * 8, [0, 4]))["energy"] == []      # under MIN_SPREAD_DB


def test_song_source_is_valid_python_and_scales_every_layer_by_the_bar_gain():
    src = codegen.song_source(_analysis(LOUDNESS, [0, 4, 8]))
    ast.parse(src)
    plan = json.loads(src.split('json.loads(r"""')[1].split('""")')[0])
    assert plan["energy"][0] == 0.0 and plan["energy"][4] == 1.0
    for layer in ("pad", "bass", "drums", "lead"):
        assert f"add({layer}," in src
    assert src.count("gain(") >= 5           # the definition plus pad, bass, drums, lead


def test_gain_spans_45_to_100_percent():
    ns = {"PLAN": {"energy": [0.0, 1.0]}}
    src = codegen.song_source(_analysis(LOUDNESS, [0, 4, 8]))
    start = src.index('ENERGY = PLAN.get("energy")')
    end = src.index("NAMES = ")
    exec(src[start:end], ns)
    assert ns["gain"](0) == 0.45 and ns["gain"](1) == 1.0 and ns["gain"](5) == 1.0
