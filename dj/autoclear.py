"""Operator-controlled auto-clear: a revision that rendered with every check passing can be cleared for air
without a click, under the rules below. OFF by default.

The switch is not an app setting, an environment variable or a tool. It is an append-only file in the library
(<library>/auto-clear.jsonl: every change with who, when and the note), absent means off, and the only writer is
the operator route in dj.library_api (POST /library/auto-clear), behind the same signed-in-person check as the
Clear button. The DJ's MCP tools neither read nor write it; tests/test_autoclear.py proves that.

When it is on, RenderJobs calls on_render_done() after every job and evaluate() decides. A revision is
auto-cleared only when ALL of these hold, else it stays pending for a manual click and the reason is shown:

  1. The job finished "done" and a valid cached render exists for the revision's current source under THIS
     toolchain fingerprint (checks.py is part of the fingerprint, so a render from before the checks changed never
     counts). The cached report re-passes dj.checks' limits: duration, loudness, peak (pass true, numbers in range).
  2. It is not cleared already, and no revoke of it was recorded under the current fingerprint (a revoke stores the
     fingerprint it was made under; a revoke without one, from before this feature, blocks auto-clear for good).
     A revoked revision is therefore auto-cleared again only after it re-renders under a new toolchain.
  3. Scope "dj" (default): the revision was written by the DJ agent (author kind agent, slug DJ_AGENT_SLUG).
     Scope "all": any author.
  4. Engine python / csound / strudel / scsynth / sonicpi: an originality declaration (provenance kind "original", or a
     CC0 licence), no source_url, and no known copyrighted title or artist named in the title or metadata.
     Engine tool (mixes, mashups): every pinned input revision is cleared right now.
     Any other engine: never auto-cleared.

The clear is appended to the same clearance log, by "auto-clear", with the rule, the render job id, the render's
sha256 and the fingerprint, so it is told apart from a person's clear. Revoke works exactly as before.
"""
from __future__ import annotations

import json
import os
import re

from dj import checks
from dj import library as libmod

ACTOR = "auto-clear"
SCOPES = ("dj", "all")
DEFAULT = {"enabled": False, "scope": "dj", "by": None, "at": None, "note": ""}
SETTINGS_FILE = "auto-clear.jsonl"
SOURCE_ENGINES = ("python", "csound", "strudel", "scsynth", "sonicpi")
CC0 = ("cc0", "cc0-1.0", "cc0 1.0")

# Well-known artists and titles. A match (whole words, case-insensitive) in the title or metadata leaves the
# revision for a person to judge; a false positive only costs one click. Not a rights database.
KNOWN_WORKS = (
    "beatles", "rolling stones", "queen", "michael jackson", "madonna", "prince", "elvis", "elvis presley", "abba",
    "pink floyd", "led zeppelin", "nirvana", "radiohead", "coldplay", "u2", "metallica", "ac/dc", "eminem", "drake",
    "beyonce", "beyoncé", "rihanna", "taylor swift", "adele", "ed sheeran", "billie eilish", "lady gaga", "kanye west",
    "the weeknd", "dua lipa", "ariana grande", "justin bieber", "bruno mars", "daft punk", "david bowie", "bob marley",
    "bob dylan", "stevie wonder", "whitney houston", "celine dion", "britney spears", "katy perry", "shakira",
    "bad bunny", "bts", "blackpink", "avicii", "deadmau5", "skrillex", "calvin harris", "david guetta", "tiesto",
    "hans zimmer", "john williams", "kraftwerk", "depeche mode", "the cure", "oasis", "arctic monkeys", "gorillaz",
    "bohemian rhapsody", "billie jean", "hey jude", "let it be",
    "smells like teen spirit", "stairway to heaven", "hotel california", "sweet child o mine", "like a prayer",
    "purple rain", "wonderwall", "shape of you", "blinding lights", "bad guy", "rolling in the deep", "despacito",
    "get lucky", "uptown funk", "happy birthday", "star wars",
    "imperial march", "harry potter", "pokemon", "pokémon", "super mario", "zelda", "tetris theme", "game of thrones",
)
_KNOWN_RE = re.compile(r"(?<![\w])(" + "|".join(re.escape(w) for w in sorted(KNOWN_WORKS, key=len, reverse=True)) + r")(?![\w])")


def dj_slug() -> str:
    return (os.environ.get("DJ_AGENT_SLUG") or "dj").strip() or "dj"


# -- the switch (operator only: dj.library_api is its one writer) ------------------------------------------------
def _path(lib):
    return lib.root / SETTINGS_FILE


def history(lib) -> list[dict]:
    p = _path(lib)
    out = []
    if p.is_file():
        for line in p.read_text().splitlines():
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            if isinstance(ev, dict):
                out.append(ev)
    return out


def settings(lib) -> dict:
    """The last valid change, or DEFAULT (off). Anything malformed reads as off."""
    for ev in reversed(history(lib)):
        if isinstance(ev.get("enabled"), bool) and ev.get("scope") in SCOPES:
            return {**DEFAULT, **{k: ev.get(k) for k in DEFAULT}}
    return dict(DEFAULT)


def set_settings(lib, enabled, scope, by: str, note: str = "") -> dict:
    """Append one change. Called by the operator route only, after it checked the caller is a signed-in person."""
    if not isinstance(enabled, bool):
        raise ValueError("enabled must be true or false")
    if scope not in SCOPES:
        raise ValueError(f"scope must be one of {', '.join(SCOPES)}")
    if not isinstance(note, str):
        raise ValueError("note must be a string")
    ev = {"enabled": enabled, "scope": scope, "by": by, "at": libmod._iso(), "note": note[:500]}
    with lib.lock():
        with open(_path(lib), "a") as f:
            f.write(json.dumps(ev, sort_keys=True) + "\n")
            f.flush()
            os.fsync(f.fileno())
        lib._touch()
    return ev


# -- eligibility ---------------------------------------------------------------------------------------------
def _checks_pass(rep: dict) -> str | None:
    """None when the cached report passes every check, else which one does not."""
    if rep.get("pass") is not True:
        return "the render did not pass its checks"
    try:
        d, l, p = float(rep["duration_s"]), float(rep["loudness_lufs"]), float(rep["peak_dbfs"])
    except (KeyError, TypeError, ValueError):
        return "the render report lacks duration, loudness or peak"
    if not checks.MIN_DURATION_S <= d <= checks.MAX_DURATION_S:
        return f"duration {d:.1f} s is outside {checks.MIN_DURATION_S:.0f}-{checks.MAX_DURATION_S:.0f} s"
    if abs(l - checks.TARGET_LUFS) > checks.LUFS_TOLERANCE:
        return f"loudness {l:.1f} LUFS is outside {checks.TARGET_LUFS:.0f} +/- {checks.LUFS_TOLERANCE:.0f} LU"
    if p > checks.PEAK_CEILING_DBFS:
        return f"peak {p:.1f} dBFS is above {checks.PEAK_CEILING_DBFS:.0f} dBFS"
    sc = rep.get("scorecard")
    if isinstance(sc, dict) and sc.get("gates_pass") is False:
        return "scorecard hard gate failed: " + ", ".join(f[5:] for f in sc.get("failing", []) if f.startswith("gate:"))
    return None


def _strings(x, depth: int = 0):
    if depth > 4:
        return
    if isinstance(x, str):
        yield x
    elif isinstance(x, dict):
        for k, v in x.items():
            yield str(k)
            yield from _strings(v, depth + 1)
    elif isinstance(x, (list, tuple)):
        for v in x:
            yield from _strings(v, depth + 1)


def known_work_in(*docs) -> str | None:
    """The first known title or artist named anywhere in these documents, or None."""
    text = " ".join(s for d in docs for s in _strings(d)).lower().replace("’", "'")
    text = re.sub(r"[_\-]+", " ", text)
    m = _KNOWN_RE.search(text)
    return m.group(1) if m else None


def _revoked_under(events: list, rev: int, fingerprint: str) -> bool:
    for e in events:
        if e.get("revision") == rev and e.get("action") == "revoke":
            if e.get("fingerprint") in (None, fingerprint):
                return True
    return False


def evaluate(lib, rc, song_id: str, revision: int, cfg: dict | None = None, found: dict | None = None,
             verify_audio: bool = True) -> dict:
    """{"eligible": bool, "rule": str} when it may be auto-cleared, {"eligible": False, "reason": str} when not.
    verify_audio=False (the Library view) reads the cache index and the report without hashing the audio;
    the real clear always verifies (RenderCache.lookup)."""
    cfg = cfg or settings(lib)
    rev = int(revision)

    def no(reason):
        return {"eligible": False, "reason": reason}

    if not cfg["enabled"]:
        return no("auto-clear is off")
    if rc is None:
        return no("no render cache")
    if lib.is_deleted(song_id):
        return no("the song is deleted")
    if lib.is_cleared(song_id, rev):
        return no("already cleared")
    if (lib.meta(song_id) or {}).get("reverse") is not None:
        return no("a re-creation of someone else's audio: only a person clears it, never auto-clear (licence or not)")
    rep = None
    if found is None and verify_audio:
        found = rc.lookup(song_id, rev)
    if found is not None and found.get("report") is not None:
        rep = found["report"]
    elif not verify_audio:
        row = rc.peek(song_id, rev)
        if row is not None:
            try:
                rep = json.loads((rc.renders / row["path"] / f"{song_id}.render.json").read_text())
            except (OSError, ValueError):
                rep = None
    if rep is None:
        return no(f"no passing render under the current toolchain ({rc.fingerprint})")
    why = _checks_pass(rep)
    if why:
        return no(why)
    if _revoked_under(lib.clearance_events(song_id), rev, rc.fingerprint):
        return no("revoked by the operator: auto-clear only after a re-render under a new toolchain")
    info = lib.revision_info(song_id, rev) or {}
    author = info.get("author") or {}
    if info.get("via") == "editor":
        return no("made in the editor: a person clears it")
    if cfg["scope"] == "dj" and not (author.get("kind") == "agent" and author.get("slug") == dj_slug()):
        return no(f"not written by the DJ agent (scope is DJ-created only; author {author.get('kind')}:{author.get('slug')})")
    try:
        song = json.loads((lib.revision_dir(song_id, rev) / "song.json").read_text())
    except (OSError, ValueError) as e:
        return no(f"unreadable song.json: {e}")
    engine = song.get("engine")
    prov = info.get("provenance") or {}
    if engine in SOURCE_ENGINES:
        declared = prov.get("declared") if isinstance(prov.get("declared"), list) else []    # never trust a default
        original = prov.get("kind") == "original" and "kind" in declared
        licence = str(prov.get("licence") or "").strip().lower() if "licence" in declared else ""
        if not original and licence not in CC0:
            return no(f"no originality declaration (provenance {prov.get('kind')!r}, licence {licence or 'none'!r})")
        if prov.get("source_url"):
            return no("provenance points at an external source")
        hit = known_work_in({k: v for k, v in song.items() if k not in ("seed", "params")}, prov, info.get("note") or "")
        if hit:
            return no(f"title or metadata names a known work or artist ({hit!r})")
        rule = "original" if original else "cc0"
        return {"eligible": True, "rule": f"{engine}: {rule} declaration, no known work named, all checks passed"}
    if engine == "tool":
        try:
            _, ins = lib.resolve_tool_song(song)
        except libmod.LibraryError as e:
            return no(f"tool song does not resolve: {e}")
        if not ins:
            return no("tool song has no inputs (a generator tool song is never auto-cleared; an operator clears it)")
        for sid, r in ins:
            if (lib.meta(sid) or {}).get("reverse") is not None:
                return no(f"input {sid} is a re-creation of someone else's audio: only a person clears this")
            if not lib.is_cleared(sid, r):
                return no(f"input {sid} r{r} is not cleared")
        return {"eligible": True, "rule": f"tool: all {len(ins)} input revision(s) cleared, all checks passed"}
    return no(f"engine {engine!r} is never auto-cleared")


def on_render_done(lib, rc, job: dict | None, log=print) -> dict | None:
    """Called by RenderJobs after every job, with the worker's own cache. Clears the revision when evaluate() allows."""
    if not job or job.get("state") != "done":
        return None
    if not settings(lib)["enabled"]:
        return None
    sid, rev = job["song_id"], int(job["revision"])
    found = rc.lookup(sid, rev)
    if found is None:
        return None
    # The switch, revokes and input clearances are re-read under the library lock, held through the append, so an
    # operator's revoke or switch-off that lands meanwhile is either seen here or ordered after this clear.
    with lib.lock():
        cfg = settings(lib)
        verdict = evaluate(lib, rc, sid, rev, cfg, found=found)
        if not verdict["eligible"]:
            return verdict
        ev = lib.clear(sid, rev, ACTOR, note=verdict["rule"],
                       extra={"rule": verdict["rule"], "render_job_id": job.get("id"), "fingerprint": rc.fingerprint,
                              "render_sha256": (found.get("report") or {}).get("sha256"), "scope": cfg["scope"]})
    log(f"auto-clear: {sid} r{rev} cleared ({verdict['rule']}; job {job.get('id')})")
    return {**verdict, "event": ev}


def attach(jobs, lib, log=print) -> None:
    """Wire auto-clear into a RenderJobs worker. RenderJobs itself never clears; it only reports a finished job."""
    def done(job, cache):
        try:
            on_render_done(lib, cache, job, log)
        except Exception as e:      # auto-clear never breaks the render worker
            log(f"auto-clear: error on job {job and job.get('id')}: {type(e).__name__}: {e}")
    jobs.on_done = done
