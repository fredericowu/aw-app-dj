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

