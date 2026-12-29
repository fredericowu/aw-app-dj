"""Operator panel layout (card 4345bf3b, the approved UX-Proto design): static checks on container/ui.

The panel is plain HTML/JS with no build step, so these read the files. They pin the behaviour the redesign must keep
(every API call the old panel made) and the operator safeguards the design adds."""
import re
from pathlib import Path

UI = Path(__file__).resolve().parent.parent / "container" / "ui"
HTML, JS, CSS = (UI / "index.html").read_text(), (UI / "app.js").read_text(), (UI / "app.css").read_text()


def test_every_endpoint_the_panel_used_is_still_called():
    for path in ('"station"', '"now-playing"', '"activity?after="', '"library/songs"', '"mirror/status"', '"library/tools"',
                 '"library/notes"', '"library/songs?deleted=1"', '"dj/status"', '"requests?after="', '"chat?after="',
                 '"queue/" + id', 'api("queue", { method: "POST"', '"library/auto-clear"', '"/render"', '"renders/"',
                 '"/delete"', '"/restore"', 'api("requests", { method: "POST"', 'api("chat", { method: "POST"', '"live.m3u8"', '"/preview"'):
        assert path in JS, path
    assert 'revisions/" + sel.rev + "/" + action' in JS          # clear and revoke


def test_tab_hashes_do_not_name_an_element():
    # #onair/#library/#dj are routes; an element with that id makes the browser scroll it under the header on load
    for t in ("onair", "library", "dj"):
        assert f'id="{t}"' not in HTML and f'id="view-{t}"' in HTML
        assert f'href="#{t}" data-tab="{t}"' in HTML


def test_risky_actions_ask_first_in_page():
    # Revoke, Delete, queue Remove and turning auto-clear on go through the in-page <dialog>; Clear is one click
    assert '<dialog id="dialog"' in HTML and "showModal" in JS
    assert re.search(r'ask\("Revoke clearance for r"', JS) and re.search(r'ask\("Delete "', JS)
    assert re.search(r'ask\("Remove from queue\?"', JS) and re.search(r'ask\("Turn on auto-clear\?"', JS)
    assert 'if (a.enabled) return setAutoClear({ enabled: false });' in JS          # turning it off needs no confirm
    assert 'if (a === "clear-rev") { act("clear"); return; }' in JS


def test_clear_button_is_short_and_the_hash_is_shown_apart():
    assert ">Clear r' + sm.revision + '</button>" in JS
    assert 'Source hash <code title=' in JS
    assert "(hash " not in JS                                    # the old long "Clear x r1 (hash ...) for air" label


def test_delete_lives_in_a_danger_zone_and_detail_has_the_five_sections():
    assert '<summary>Danger zone</summary>' in JS and 'data-action="delete"' in JS
    assert 'var SECTIONS = ["Overview", "Preview", "Clearance", "Revisions", "Source"];' in JS


def test_auto_clear_and_its_explainer_are_operator_only():
    box = HTML[HTML.index('<section class="box auto" id="autoclear"'):HTML.index("</section>", HTML.index('id="autoclear"'))]
    assert " hidden>" in box.split("\n")[0] and '<details id="auto-help">' in box
    assert '$("autoclear").hidden = !a;' in JS                   # the server sends auto_clear only to a signed-in person


def test_mobile_shows_list_or_detail_with_a_back_button():
    assert ".show-detail .catalog" in CSS and ".library:not(.show-detail) .detail{display:none}" in CSS
    assert 'data-action="back"' in JS and '$("library-wrap").classList.add("show-detail")' in JS


def test_a_preview_never_keeps_playing_without_its_controls():
    # review of PR 34: leaving Library, a section without the player, or the mobile detail pauses the shared preview
    assert 'if (!$("pv-btn")) PV.audio.pause();' in JS
    assert 'if (S.tab !== "library") PV.audio.pause();' in JS
    assert '$("library-wrap").classList.remove("show-detail"); PV.audio.pause();' in JS
    assert "PV.audio.pause(); Player.start();" in JS                 # Listen never mixes the stream with a preview



def test_gap_features_call_their_endpoints():
    # card 4345bf3b-9510-8171: reorder, rotation, lineups, peak and the inline result player
    for path in ('"queue/" + id + "/move"', 'api("station/rotation")', 'api("station/rotation", { method: "POST"',
                 'api("lineups")', 'api("lineups", { method: "POST"', 'api("queue/lineup", { method: "POST"',
                 'fact("Peak"', 'revisions/" + rev + "/preview"'):
        assert path in JS, path
    for el in ('id="rotation-list"', 'id="excluded"', 'id="lineups"', 'id="lineup-queue"', 'id="lineup-save"', 'data-reorder="1"'):
        assert el in HTML, el


def test_gap_actions_that_change_the_station_ask_first():
    # taking a song out of rotation and queueing a lineup change what airs: both confirm in the page dialog
    assert re.search(r'ask\("Take " \+ t \+ " out of rotation\?"', JS)
    assert re.search(r'ask\("Queue " \+ l\.name \+ "\?"', JS)
    assert "clear" not in JS[JS.index("function setRotation"):JS.index("/* ---------- Lineups")].lower().replace("clear(", "")


def test_result_player_never_plays_over_the_stream_or_a_preview():
    assert "RP.audio.pause(); PV.audio.pause(); Player.start();" in JS
    assert 'if (S.tab !== "dj") RP.audio.pause();' in JS
    assert "RP.audio.pause(); var p = PV.audio.play();" in JS and "PV.audio.pause(); var p = RP.audio.play();" in JS
    play = JS[JS.index("function toggleResult"):JS.index("function openInLibrary")]
    assert "if (Player.wanted) { Player.stop();" in play                # a result never plays over the live stream


def test_render_bar_counts_and_render_all_are_wired():
    # Library shows rendered / not rendered / failed counts and a Render all missing/failed action (POST library/render-missing)
    assert 'id="rb-counts"' in HTML and 'id="render-all"' in HTML and "Render all missing/failed" in HTML
    assert 'api("library/render-missing", { method: "POST"' in JS and '$("render-all").addEventListener("click", renderAll)' in JS
    assert "function whyShort(" in JS and '" (" + why + ")"' in JS            # the failure reason is on the status chip itself


def test_a_failed_revision_with_an_older_render_still_offers_retry():
    assert "older-render" in JS and JS.count('id="render-slot"') >= 2         # the render control is mounted in both layouts


def test_song_editor_is_its_own_view_and_calls_its_endpoints():
    # the Library detail pane is rebuilt from a string on poll changes: the editor must not live in it (it would wipe a textarea)
    assert 'id="view-edit"' in HTML and 'id="view-edit"' not in HTML[HTML.index('id="detail"'):HTML.index('id="view-edit"')]
    assert 'data-action="edit"' in JS and '"edit/" + S.sel.sid + "/" + S.sel.rev' in JS
    assert '"/revisions", { method: "POST", body: r.body }' in JS and '"/feedback", { method: "POST"' in JS
    assert 'DRAFT_PREFIX = "agentsfm.edit."' in JS and "Save as new revision" in JS


def test_every_on_demand_player_shares_one_seek_component():
    # card 4455bf3b: the editor player had no seek bar; Library, editor and result players use ONE component
    for fn in ("function seekInput(", "function seekSync(", "function seekAudio("):
        assert JS.count(fn) == 1
    assert 'seekInput("ed-seek"' in JS and 'id="pv-seek" class="seek"' in JS and "rpSeekNode(" in JS
    assert 'document.addEventListener("input"' in JS
    assert "input.seek" in CSS
    # the reload logic keeps working: a seek loads through pvLoad, which carries the render token (?v=)
    assert 'pvLoad(E.sid, E.rev, E.d && E.d.render_token); seekAudio(PV.audio' in JS
    assert '"?v=" + encodeURIComponent(tok)' in JS


def test_try_it_has_its_own_player_and_a_visible_reason_for_tool_songs():
    # card 4455bf3b-81de: Try it renders the unsaved text as a draft; own Audio, never PV or RP, the shared seek component
    assert 'id: "ed-try"' in JS and "▶ Try it" in JS
    assert "var TRY = { audio: new Audio()" in JS
    assert 'seekInput("ed-try-seek"' in JS and 'id === "ed-try-seek"' in JS
    assert "Try is not available for tool songs yet: Save and Render" in JS and '"aria-describedby", "ed-try-why"' in JS
    assert 'api("drafts", { method: "POST"' in JS and "This try expired: click Try it again" in JS
    assert "a saved render would fail: " in JS and "Waiting for a library render" in JS and "Rendering your try…" in JS
    # one sound at a time: starting the try pauses PV and RP, and each of them (and the radio) pauses the try
    assert "PV.audio.pause(); RP.audio.pause(); var p = TRY.audio.play()" in JS
    assert JS.count("TRY.audio.pause();") >= 5
    # the click never touches the browser draft, the built flag, the hash or the Library poll
    body = JS[JS.index("function edTry() {"):JS.index("function edShowFile(")]
    for forbidden in ("edStoreDraft", "E.built", "location.hash", "pollLibrary", "localStorage", ".value ="):
        assert forbidden not in body
