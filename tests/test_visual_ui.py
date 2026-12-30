"""Song editor visualizer and band audition (card 4455bf3b, slices S1+S2): static checks on container/ui, in the style of test_panel_ui.py.

The UI is plain JS with no build step, so these read the files. The browser behaviour is driven by tests/e2e/visual_flow.js."""
import re
from pathlib import Path

from dj import bands

UI = Path(__file__).resolve().parent.parent / "container" / "ui"
HTML, JS = (UI / "index.html").read_text(), (UI / "app.js").read_text()


def test_band_constant_in_the_ui_matches_dj_bands():
    m = re.search(r"var BANDS = (\[\[.*?\]\]);", JS)
    assert m, "BANDS constant missing from app.js"
    ui = [(n, int(lo), None if hi == "null" else int(hi)) for n, lo, hi in re.findall(r'\["([a-z-]+)", (\d+), (null|\d+)\]', m.group(1))]
    assert ui == list(bands.BANDS)


def test_visual_section_sits_in_the_right_stack_above_render():
    stack = HTML[HTML.index('id="ed-chat"'):HTML.index('id="ed-score"')]
    assert stack.index('id="ed-visual"') < stack.index('id="ed-render"')


def test_audio_graph_is_made_in_the_play_click_and_wraps_each_element_once():
    assert JS.count("createMediaElementSource(PV.audio)") == 1 and JS.count("createMediaElementSource(TRY.audio)") == 1
    assert re.search(r"function edTogglePlay\(\) \{\s*var k = edPlayKey\(\);\s*visEnsure\(\);", JS)          # before PV.audio.play()
    assert "visResume()" in JS[JS.index("function togglePreview"):JS.index("function playerHtml")]               # Library Play sample after a visit
    assert "visEnsure();" in JS[JS.index("function edTry() {"):JS.index("function edShowFile")]                  # Try it click
    assert "an.connect(ctx.destination)" in JS and "f.Q.value = 20 * Math.log10(q)" in JS                      # dB Q of low/high-pass


def test_band_state_is_in_memory_only_and_cleared_on_leaving():
    vis = JS[JS.index("var VIS ="):JS.index("function edActiveLabels")]
    assert "localStorage" not in vis and "sessionStorage" not in vis
    assert re.search(r"function closeEditor\(\) \{.*?visReset\(\);", JS, re.S)
    assert re.search(r"function openEditor\(.*?visReset\(\);", JS, re.S)


def test_visualizer_is_read_only_and_leaves_the_on_air_player_alone():
    vis = JS[JS.index("var VIS ="):JS.index("function edActiveLabels")]
    vis = vis.replace(vis[vis.index("/* ---- band mutes written into"):vis.index("function edVisualClick")], "")    # the code-mute section saves; this one never does
    assert 'method: "POST"' not in vis and "method:" not in vis                    # one GET, no write path
    assert "Player." not in vis and "RP." not in vis
    assert "/waveform" in vis


def test_draft_waveform_replaces_the_saved_one_while_a_try_is_open():
    vis = JS[JS.index("var VIS ="):JS.index("function edActiveLabels")]
    assert "drafts/" in JS[JS.index("function edTry()"):JS.index("function edShowFile")] and '"/waveform"' in JS[JS.index("function edTry()"):JS.index("function edShowFile")]
    assert "VIS.draft ? VIS.draft.wave : VIS.wave" in vis and "seekAudio(TRY.audio, at)" in vis
    assert re.search(r"function edTryReset\(\) \{.*?VIS\.draft = null; visDrawWave\(\)", JS, re.S)       # closing/expiring goes back to the saved waveform


def test_a_failed_render_is_never_a_dead_end():
    """QA on v0.48.0: a muted revision that failed to render showed no way back (the band panel, with its Reset, only shows with audio)."""
    body = JS[JS.index("function edRenderRight()"):JS.index("// like / dislike")]
    assert 'rs.state === "failed" && d.parent' in body
    assert 'id: "ed-recover-back"' in body and '"data-value": String(d.parent)' in body          # opens the parent revision
    assert 'id: "ed-recover-reset"' in body and '"data-vis": "reset-code"' in body                # or saves the code without its mutes
    assert 'if (what === "reset-code") return visSaveCode(true);' in JS
    assert "clear === true ? [] : visMutedList()" in JS
