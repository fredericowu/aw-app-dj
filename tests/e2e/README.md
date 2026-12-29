# Operator panel browser tests

`panel_flow.js` drives the real panel (Library list, render status chips with the failure reason, Play sample, Retry
render, Render all missing/failed) against `fixture_server.py`, which serves the real panel files and Library routes on a
throwaway library with a stand-in renderer (no music engine needed).

    python -m tests.e2e.fixture_server --port 8765          # fresh library each run: 3 rendered, 5 not, 1 flaky, 1 broken
    # Kali Playwright MCP: copy panel_flow.js under /opt/aw-workspace/.tmp/playwright/ (its allowed root), set BASE to
    # the fixture's host:port, then browser_run_code_unsafe(filename=...). Plain Playwright: call the function with a page.

The fixture must be restarted between runs (the flow renders the library). Last run: 15/15 steps passed (2026-12-23, Kali Chromium).

`editor_flow.js` (song editor P1, card 4445bf3b) drives Edit, Save as new revision, Render, Play, element labels and a reload
against a FRESH fixture (set BASE to the fixture's address). Last run: 12/12 steps passed (2026-12-28, shared Playwright).

`editor_chat_flow.js` (song editor P2, card 4445bf3b) drives the song chat in the Edit view against a FRESH fixture (port 8766 in the
script, set BASE): the fixture's stand-in platform saves revisions through the real editor tools. Last run: 14/14 steps passed
(2026-12-28, shared Playwright). The 404s in the console are station routes the fixture does not mount.

`panel_flow.js` also covers the Radio panel like/dislike of the heard track (card 4455bf3b): stubs the station and a fake native HLS player; 7 steps (disabled before Listen, five clicks never five likes, replace, retract, crossfade disables).
