"""The operator's taste, read-only: stars and like/dislike labels summed into counts per engine, measured tempo and key,
and element. Pure over a Library: it reads ratings.json, feedback.jsonl, meta.json and renders.json and writes nothing.

What it will not say (the same refusal as dj/editortools.py for a re-creation of someone else's audio):
- no rater identity, no free-text note and no song title or id: only counts per value;
- a song that re-creates someone else's recording (meta `reverse`) and a deleted song do not count at all;
- one vote per person per revision: their whole-revision label (latest one that is not retracted) if they made one, else
  their stars (4-5 like, 3 neutral, 1-2 dislike). A retracted label is as if it was never made.
Element votes (a like/dislike of one element, e.g. "bass") are counted per person per revision per element, the same way.

Below MIN_VOTES like/dislike votes (neutral ones do not count toward it) the answer is `{"enough": false, ...}`, never a profile built from a handful of clicks.
"""
from dj import library as libmod

MIN_VOTES = 5            # like/dislike revision votes (people x revisions) needed before any profile is shown
TOP_ELEMENTS = 10        # element labels are free text: only the most voted ones are listed
TEMPO_BANDS = ((90, "under 90 BPM"), (110, "90-109 BPM"), (130, "110-129 BPM"), (150, "130-149 BPM"), (None, "150 BPM and up"))
NOT_ENOUGH = "not enough data yet"


def _band(bpm) -> str | None:
    if isinstance(bpm, bool) or not isinstance(bpm, (int, float)) or bpm != bpm or bpm <= 0:
        return None
    return next(name for top, name in TEMPO_BANDS if top is None or bpm < top)


def _stars_verdict(stars) -> str | None:
    if isinstance(stars, bool) or not isinstance(stars, int) or not 1 <= stars <= 5:
        return None
    return "like" if stars >= 4 else "dislike" if stars <= 2 else "neutral"


def _measured(lib, sid: str, rev: int) -> tuple[str | None, str | None]:
    """(tempo band, key) of the newest render of the revision that has a scorecard measurement."""
    recs = [r for r in lib.renders(sid, rev).values() if isinstance(r, dict) and isinstance(r.get("scorecard"), dict)]
    for r in sorted(recs, key=lambda r: str(r.get("rendered_at") or ""), reverse=True):
        style = r["scorecard"].get("style") or {}
        bpm = (style.get("tempo") or {}).get("measured_bpm")
        key = (style.get("key") or {}).get("measured")
        if bpm is not None or key:
            return _band(bpm), (key.strip()[:20] if isinstance(key, str) and key.strip() else None)
    return None, None


def _add(table: dict, value: str, verdict: str) -> None:
    row = table.setdefault(value, {"liked": 0, "disliked": 0, "neutral": 0})
    row["liked" if verdict == "like" else "disliked" if verdict == "dislike" else "neutral"] += 1


def _rows(table: dict, limit: int | None = None) -> list[dict]:
    out = [{"value": v, **c, "votes": c["liked"] + c["disliked"] + c["neutral"]} for v, c in table.items()]
    out.sort(key=lambda r: (-r["votes"], r["value"]))
    return out[:limit] if limit else out


def profile(lib) -> dict:
    engine, tempo, key, element = {}, {}, {}, {}
    total = {"like": 0, "dislike": 0, "neutral": 0}
    for sid in lib.live_song_ids():
        meta = lib.meta(sid) or {}
        if meta.get("reverse") is not None:
            continue
        try:
            doc, lines = lib.ratings_doc(sid), lib.feedback_lines(sid)
        except (libmod.LibraryError, OSError, ValueError):
            continue                                            # an unreadable file is no signal, never a failed answer
        retracted = {l.get("ref") for l in lines if l.get("action") == "retract"}
        for rev in lib.revisions(sid):
            votes, el_votes = {}, {}
            for rater, v in (doc.get(str(rev)) or {}).items():
                verdict = _stars_verdict(v.get("stars")) if isinstance(v, dict) else None
                if verdict:
                    votes[rater] = verdict
            labelled = {}
            for l in lines:                                     # file order is oldest first: the last label per person wins
                if (l.get("action") != "label" or l.get("revision") != rev or l.get("id") in retracted
                        or l.get("verdict") not in ("like", "dislike")):
                    continue
                if l.get("scope") == "revision":
                    labelled[str(l.get("by"))] = l["verdict"]
                elif l.get("scope") == "element" and isinstance(l.get("element"), str) and l["element"].strip():
                    el_votes[(str(l.get("by")), l["element"].strip().lower()[:libmod.Library.ELEMENT_MAX])] = l["verdict"]
            votes.update(labelled)                              # a label replaces that person's stars: one vote each
            tempo_band, key_name = _measured(lib, sid, rev)
            for verdict in votes.values():
                total[verdict] += 1
                if meta.get("engine"):
                    _add(engine, str(meta["engine"]), verdict)
                if tempo_band:
                    _add(tempo, tempo_band, verdict)
                if key_name:
                    _add(key, key_name, verdict)
            for (_, name), verdict in el_votes.items():
                _add(element, name, verdict)
    n = total["like"] + total["dislike"]                        # a 3-star shrug is no taste signal: it does not open the gate
    if n < MIN_VOTES:
        return {"enough": False, "message": NOT_ENOUGH, "votes": n, "min_votes": MIN_VOTES}
    return {"enough": True, "votes": n + total["neutral"], "min_votes": MIN_VOTES, "liked": total["like"], "disliked": total["dislike"],
            "neutral": total["neutral"],
            "engine": _rows(engine), "tempo": _rows(tempo), "key": _rows(key), "element": _rows(element, TOP_ELEMENTS),
            "how": ("One vote per person per revision: their like/dislike of the whole revision if they gave one, else their "
                    "stars (4-5 like, 3 neutral, 1-2 dislike). Retracted labels do not count. Tempo and key are what the "
                    "scorecard measured; element is the label text. No names, notes or titles.")}
