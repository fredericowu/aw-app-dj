"""The DJ's music reference library: read-only markdown notes and tested engine snippets under knowledge/.

The DJ agent has no files, web or knowledge base, so this tree ships in the image (/app/knowledge) and is read only
through the get_music_reference tool. A topic is a path below knowledge/ (".md" optional for notes); a bare name is
looked up as a style, then as a cookbook. Nothing outside the tree can be named: topics are a strict slug path.
"""
from __future__ import annotations

import os
import re
from pathlib import Path

ROOT = Path(os.environ.get("DJ_KNOWLEDGE_DIR") or Path(__file__).resolve().parent.parent / "knowledge")
# The aw-dj skill: one file, contributed to the workspace skills and also served here, so the DJ agent (no workspace
# access) reads the same text through get_music_reference(topic="aw-dj").
SKILL = Path(os.environ.get("DJ_SKILL_FILE") or Path(__file__).resolve().parent.parent / "skills" / "aw-dj" / "SKILL.md")
SKILL_TOPICS = ("aw-dj", "skill", "skills/aw-dj")
# One engine skill per engine, skills/aw-dj-<engine>/SKILL.md, read as topic "aw-dj-<engine>".
ENGINES = ("python", "csound", "strudel", "scsynth", "sonicpi", "tool")
SUFFIXES = (".md", ".js", ".py", ".csd")
_TOPIC = re.compile(r"^[a-z0-9][a-z0-9-]*(/[a-z0-9][a-z0-9.-]*){0,2}$")


class KnowledgeError(ValueError):
    pass


def engine_skill(topic: str) -> Path | None:
    """skills/aw-dj-<engine>/SKILL.md for a topic like "aw-dj-sonicpi", else None."""
    if topic.startswith("aw-dj-") and topic[6:] in ENGINES:
        p = SKILL.parent.parent / topic / "SKILL.md"
        return p if p.is_file() else None
    return None


def topics(root: Path | None = None) -> list[str]:
    """Every readable topic, as the path to pass back (notes without .md)."""
    root = root or ROOT
    out = ["aw-dj"] if SKILL.is_file() else []
    out += [f"aw-dj-{e}" for e in ENGINES if engine_skill(f"aw-dj-{e}")]
    for p in sorted(root.rglob("*")):
        if p.is_file() and p.suffix in SUFFIXES:
            rel = p.relative_to(root).as_posix()
            out.append(rel[:-3] if rel.endswith(".md") else rel)
    return out


def resolve(topic: str | None, root: Path | None = None) -> Path:
    root = (root or ROOT).resolve()
    t = (topic or "index").strip().strip("/").lower()
    if t in SKILL_TOPICS and SKILL.is_file():
        return SKILL
    if engine_skill(t):
        return engine_skill(t)
    if t in ("index", "index.md"):
        t = "INDEX.md"
    elif len(t) > 120 or not _TOPIC.match(t) or ".." in t:
        raise KnowledgeError(f"bad topic {topic!r}: use a path like styles/deep-house or snippets/strudel/drums.js")
    cands = [t] if t == "INDEX.md" else [t, f"{t}.md"]
    if "/" not in t:
        cands += [f"styles/{t}.md", f"cookbook/{t}.md"]
    for c in cands:
        p = (root / c).resolve()
        if p.is_file() and p.suffix in SUFFIXES and root in p.parents:
            return p
    raise FileNotFoundError(t)


def sections(text: str) -> list[str]:
    return [m.group(1).strip() for m in re.finditer(r"^## +(.+)$", text, re.M)]


def section_text(text: str, name: str) -> str | None:
    want = name.strip().lower()
    parts = re.split(r"(?m)^(?=## )", text)
    for part in parts:
        if part.startswith("## ") and part[3:].splitlines()[0].strip().lower() == want:
            return part.rstrip() + "\n"
    return None


def read(topic: str | None = None, section: str | None = None, root: Path | None = None) -> dict:
    root = root or ROOT
    try:
        p = resolve(topic, root)
    except KnowledgeError as e:
        return {"error": "bad_topic", "message": str(e)}
    except FileNotFoundError:
        return {"error": "no_such_topic", "message": f"no reference named {topic!r}; see topics", "topics": topics(root)}
    text = p.read_text()
    if p == SKILL:
        rel = "aw-dj.md"
    elif p.name == "SKILL.md" and p.parent.name.startswith("aw-dj-"):
        rel = p.parent.name + ".md"
    else:
        rel = p.relative_to(Path(root).resolve()).as_posix()
    out = {"topic": rel[:-3] if rel.endswith(".md") else rel, "sections": sections(text) if p.suffix == ".md" else []}
    if section:
        s = section_text(text, section)
        if s is None:
            return {**out, "error": "no_such_section", "message": f"{rel} has no section {section!r}"}
        out.update(section=section, text=s)
    else:
        out["text"] = text
    return out
