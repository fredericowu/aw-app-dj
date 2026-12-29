"""The one write path for a person's edit of a song: always a NEW immutable revision, parented on the revision that was edited.

save_edit reads the parent revision's directory, overlays the sent files, drops the removed ones and keeps every other
file byte for byte (binary and large files included). Params, seed and provenance are inherited from the PARENT, never
from the song's current revision, and provenance is never improved by an edit. borrowed_from pins each source revision by source_sha256 into provenance.borrowed_from
(a source that is not a declared original or CC0 turns the revision into kind adapted with nothing declared). The new revision is uncleared like every
other one, carries via="editor" in revision.json (not hashed) so auto-clear leaves it to a person, and is queued for
rendering the way the DJ's own writes are.
"""
from __future__ import annotations

import json
from pathlib import Path

from dj import library as libmod

MAX_FILE_BYTES = 256 * 1024
MAX_TOTAL_BYTES = 1024 * 1024
STRUDEL_LIKE = ("strudel", "sonicpi")
SKIP = ("song.json", *libmod.NOT_HASHED)


def tripwire(files, meta) -> None:
    """A generated re-creation carries a marker line. Copying its code into a song that is not itself a re-creation is the
    easy way round the licence gate, so it is refused (a tripwire for accidents: it stops carelessness, not intent)."""
    from dj.reverse.jobs import TRIPWIRE
    if meta is not None and meta.get("reverse") is not None:
        return
    if any(isinstance(t, str) and TRIPWIRE in t for t in (files or {}).values()):
        raise ValueError("this code was generated as a re-creation of someone's recording and is private by rule: "
                         "write your own song instead of copying it (revise the re-creation song itself if you want to edit it)")


MAX_BORROWED = 8
CC0 = ("cc0", "cc0-1.0", "cc0 1.0")


def _declared_free(prov: dict) -> bool:
    """True when a revision's provenance is a declared original or a declared CC0 work (what auto-clear trusts)."""
    declared = prov.get("declared") if isinstance(prov.get("declared"), list) else []
    if prov.get("kind") == "original" and "kind" in declared:
        return True
    return "licence" in declared and str(prov.get("licence") or "").strip().lower() in CC0


def _borrow_pins(lib, song_id: str, borrowed_from) -> tuple[list[dict], bool]:
    """Validate borrowed_from=[{song_id, revision, element}] and pin each source by its source_sha256.
    Returns (pins, all_free). Called under the library lock. A re-creation song (meta.reverse) is refused as a source unless
    it is the edited song itself; the marker is song-level and is never copied onto the edited song."""
    if not isinstance(borrowed_from, list) or len(borrowed_from) > MAX_BORROWED:
        raise ValueError(f"borrowed_from must be a list of at most {MAX_BORROWED} {{song_id, revision, element}} objects")
    pins, free = [], True
    for b in borrowed_from:
        if not isinstance(b, dict):
            raise ValueError("each borrowed_from entry must be an object {song_id, revision, element}")
        sid, rev, el = b.get("song_id"), b.get("revision"), b.get("element")
        if not isinstance(sid, str) or not sid or isinstance(rev, bool) or not isinstance(rev, int) \
                or not isinstance(el, str) or not el.strip():
            raise ValueError("each borrowed_from entry needs song_id (text), revision (integer) and element (text)")
        libmod.check_slug(sid, "song id")
        smeta = lib.meta(sid)
        if smeta is None or smeta.get("deleted_at"):
            raise libmod.LibraryError(f"borrowed_from: no such song {sid}")
        if smeta.get("reverse") is not None and sid != song_id:
            raise ValueError(f"reverse_source: {sid} re-creates someone else's recording and is private: nothing can be borrowed from it")
        if rev not in lib.revisions(sid):
            raise libmod.LibraryError(f"borrowed_from: no live revision {rev} of {sid}")
        sd = lib.revision_dir(sid, rev)
        sinfo = lib.revision_info(sid, rev) or {}
        pins.append({"song_id": sid, "revision": rev, "element": el.strip()[:120], "source_sha256": libmod.dir_source_sha256(sd)})
        free = free and _declared_free(sinfo.get("provenance") or {})
    return pins, free


def _parent_files(d: Path) -> dict[str, bytes]:
    return {p.relative_to(d).as_posix(): p.read_bytes() for p in sorted(d.rglob("*"))
            if p.is_file() and p.relative_to(d).as_posix() not in SKIP and not p.name.endswith(".tmp")}


def _check_name(name) -> str:
    if not isinstance(name, str) or not name:
        raise ValueError("file names must be non-empty text")
    rel = Path(name)
    if rel.is_absolute() or ".." in rel.parts or name in SKIP or rel.name in libmod.NOT_HASHED or name.endswith(".tmp"):
        raise ValueError(f"bad source file name {name!r}")
    return name


def overlay(lib, song_id: str, parent, files: dict | None, remove: list | None, params: dict | None, seed,
            title: str | None = None) -> dict:
    """Validate an edit request and overlay it on revision `parent`: the half of a save that decides what the new source
    would be. Raises ValueError for a bad request, LibraryError for a missing song or revision. Takes the library lock
    itself (re-entrant). Returns {meta, pdoc, pinfo, engine, doc, old, new, pparams, nparams}; nothing is written."""
    files = files if files is not None else {}
    remove = remove if remove is not None else []
    if not isinstance(files, dict) or not isinstance(remove, list):
        raise ValueError("files must be an object of name to text and remove a list of names")
    if params is not None and not isinstance(params, dict):
        raise ValueError("params must be an object")
    if seed is not None and (isinstance(seed, bool) or not isinstance(seed, int)):
        raise ValueError("seed must be an integer")
    if title is not None and (not isinstance(title, str) or not title.strip()):
        raise ValueError("title must be non-empty text")
    with lib.lock():
        meta = lib.meta(song_id)
        if meta is None:
            raise libmod.LibraryError(f"no such song {song_id}")
        if meta.get("deleted_at"):
            raise libmod.LibraryError(f"song {song_id} is deleted: restore it before editing")
        parent = int(parent)
        if parent not in lib.revisions(song_id):
            raise libmod.LibraryError(f"no revision {parent} of {song_id}")
        d = lib.revision_dir(song_id, parent)
        pdoc = json.loads((d / "song.json").read_text())
        pinfo = lib.revision_info(song_id, parent) or {}
        engine = pdoc["engine"]
        old = _parent_files(d)
        new = dict(old)
        sent, total = {}, 0
        for name, text in files.items():
            _check_name(name)
            if not isinstance(text, str):
                raise ValueError("files must map file names to text")
            data = text.encode()
            if len(data) > MAX_FILE_BYTES:
                raise ValueError(f"{name} is larger than {MAX_FILE_BYTES // 1024} KB")
            total += len(data)
            sent[name] = text
            new[name] = data
        if total > MAX_TOTAL_BYTES:
            raise ValueError(f"files are larger than {MAX_TOTAL_BYTES // 1024} KB in total")
        for name in remove:
            _check_name(name)
            if name not in old:
                raise ValueError(f"cannot remove {name!r}: the parent revision has no such file")
            if name in sent:
                raise ValueError(f"{name!r} is both sent and removed")
            new.pop(name)
        tripwire(sent, meta)
        doc = dict(pdoc)
        if title is not None:
            doc["title"] = title.strip()[:120]
        if seed is not None:
            doc["seed"] = seed
        pparams = pinfo.get("params", pdoc.get("params", {})) or {}
        nparams = dict(pparams if params is None else params)
        if engine in STRUDEL_LIKE and "seconds" not in nparams and "seconds" in pparams:
            nparams["seconds"] = pparams["seconds"]
        doc["params"] = nparams
    return {"meta": meta, "pdoc": pdoc, "pinfo": pinfo, "engine": engine, "doc": doc, "old": old, "new": new,
            "pparams": pparams, "nparams": nparams}


def save_edit(lib, jobs, song_id: str, parent: int, files: dict | None, remove: list | None, params: dict | None, seed,
              title: str | None, note: str, author: dict, borrowed_from=None, tool: dict | None = None,
              inputs: list | None = None) -> dict:
    """Save an edit of revision `parent` as a new revision. Raises ValueError for a bad request, LibraryError for a
    missing song or revision. Returns {song_id, revision, parent, source_sha256, cleared, render}."""
    files = files if files is not None else {}
    remove = remove if remove is not None else []
    if not isinstance(note, str):
        raise ValueError("note must be text")
    with lib.lock():
        ov = overlay(lib, song_id, parent, files, remove, params, seed, title)
        pdoc, pinfo, engine, doc, old, new, pparams, nparams = (ov[k] for k in
                                                                ("pdoc", "pinfo", "engine", "doc", "old", "new", "pparams", "nparams"))
        parent = int(parent)
        if engine == "tool":
            if files or remove:
                raise ValueError("a tool song has no source files: edit its tool pin, inputs and params")
            ptool = pdoc.get("tool") or {}
            tool = tool if tool is not None else {"id": ptool.get("id"), "revision": ptool.get("revision")}
            inputs = inputs if inputs is not None else [{"song_id": i["song_id"], "revision": i["revision"]} for i in pdoc.get("inputs") or []]
            tdoc = lib._tool_song_doc({k: doc[k] for k in ("id", "title", "seed")}, tool, inputs, nparams)
            if tdoc == pdoc and nparams == pparams:
                raise ValueError("nothing changed: this save is identical to the revision it was made from")
        else:
            if tool is not None or inputs is not None:
                raise ValueError("tool and inputs apply to tool songs only")
            if doc["entry"] not in new:
                raise ValueError(f"entry file {doc['entry']!r} is not among the files")
            if doc == pdoc and new == old and nparams == pparams:
                raise ValueError("nothing changed: this save is identical to the revision it was made from")
        prov = dict(pinfo.get("provenance") or {"kind": "original", "declared": []})
        if borrowed_from:
            pins, free = _borrow_pins(lib, song_id, borrowed_from)
            if not free:        # provenance never improves by borrowing
                prov.update(kind="adapted", declared=[])
            prov["borrowed_from"] = [*(prov.get("borrowed_from") or []), *pins]     # what the parent borrowed is still in the code
        note = note[:1000]
        seed_used = doc["seed"]
        if engine == "tool":
            info = lib.add_tool_song_revision(song_id, {k: doc[k] for k in ("id", "title", "seed")}, tool, inputs, nparams,
                                              author, prov, note=note, parent=parent, extra={"via": "editor"}, seed=seed_used)
        else:
            info = lib.add_revision(song_id, doc, new, author, prov, note=note, params=nparams, seed=seed_used,
                                    parent=parent, extra={"via": "editor"})
    try:
        render = jobs.auto_submit(song_id, int(info["revision"])) if jobs is not None else {"submitted": False, "skipped": "no render jobs"}
    except Exception as e:      # the revision is saved; a render can still be started by hand
        render = {"submitted": False, "skipped": f"{type(e).__name__}: {e}"}
    return {"song_id": song_id, "revision": info["revision"], "parent": parent, "source_sha256": info["source_sha256"],
            "cleared": False, "render": render}
