"""station.db: SQLite (WAL) holding an index rebuilt from the library files, the render-cache
index and the mirror state, plus (migration 2) the live station state: queue, timeline, activity.
The index tables are not authoritative: delete the file and reindex(). The three station tables
are the exception: they are live state that cannot be rebuilt, and are lost on restore or when
the file is deleted, by design (the station then starts with an empty queue and airs rotation).
Play history is kept in the library (append_play), which is mirrored. reindex() only touches
INDEX_TABLES, so the station tables survive it.

Migrations are ordered and tracked by PRAGMA user_version. Later cards append to MIGRATIONS;
never edit an entry that has shipped. An entry is SQL text or a callable(conn) for a step that has to look
before it writes (ALTER TABLE ADD COLUMN has no IF NOT EXISTS in SQLite).
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

MIGRATIONS = [
    # 1: the index of the library files, the render cache, mirror state
    """
    CREATE TABLE songs (id TEXT PRIMARY KEY, title TEXT, engine TEXT, current_revision INTEGER,
                        archived INTEGER, created_at TEXT, created_by TEXT);
    CREATE TABLE revisions (song_id TEXT, revision INTEGER, parent INTEGER, created_at TEXT,
                            author_kind TEXT, author_slug TEXT, run_id TEXT, prov_kind TEXT,
                            source_url TEXT, licence TEXT, source_sha256 TEXT, seed TEXT, params TEXT,
                            note TEXT, PRIMARY KEY (song_id, revision));
    CREATE TABLE clearance (song_id TEXT, seq INTEGER, revision INTEGER, action TEXT, source_sha256 TEXT,
                            by TEXT, at TEXT, note TEXT, PRIMARY KEY (song_id, seq));
    CREATE TABLE lineups (slug TEXT PRIMARY KEY, name TEXT, author TEXT, created TEXT, updated TEXT,
                          entries TEXT);
    CREATE TABLE render_cache (song_id TEXT, revision INTEGER, source_sha256 TEXT, fingerprint TEXT,
                               path TEXT, sha256 TEXT, size_bytes INTEGER, duration_s REAL,
                               loudness_lufs REAL, created_at REAL, last_used_at REAL, pinned INTEGER DEFAULT 0,
                               PRIMARY KEY (song_id, revision, source_sha256, fingerprint));
    CREATE TABLE kv (key TEXT PRIMARY KEY, value TEXT);
    """,
    # 2: live station state (Agents FM 03): queue, timeline, activity
    """
    CREATE TABLE queue (id INTEGER PRIMARY KEY AUTOINCREMENT, song_id TEXT NOT NULL, revision INTEGER NOT NULL,
                        crossfade_s REAL NOT NULL, requested_by TEXT, state TEXT NOT NULL, reason TEXT,
                        sort_key REAL NOT NULL, created_at REAL NOT NULL, updated_at REAL NOT NULL);
    CREATE TABLE timeline (id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT, song_id TEXT NOT NULL,
                           revision INTEGER NOT NULL, title TEXT, engine TEXT, start_sample INTEGER NOT NULL,
                           end_sample INTEGER NOT NULL, fade_in_s REAL, fade_out_s REAL, source TEXT NOT NULL,
                           queue_id INTEGER, played INTEGER DEFAULT 0);
    CREATE TABLE activity (id INTEGER PRIMARY KEY AUTOINCREMENT, at REAL NOT NULL, kind TEXT NOT NULL,
                           song_id TEXT, revision INTEGER, queue_id INTEGER, detail TEXT);
    """,
    # 3: sandboxed render jobs (Agents FM 04): the job table is live state, the two tool tables are index tables
    """
    CREATE TABLE render_jobs (id INTEGER PRIMARY KEY AUTOINCREMENT, song_id TEXT NOT NULL, revision INTEGER NOT NULL,
                              requested_by TEXT, state TEXT NOT NULL, reason TEXT, limit_hit TEXT, cache_hit INTEGER,
                              sandboxed INTEGER, created_at REAL NOT NULL, started_at REAL, finished_at REAL, wall_time_s REAL);
    CREATE TABLE tools (id TEXT PRIMARY KEY, title TEXT, current_revision INTEGER, created_at TEXT, created_by TEXT);
    CREATE TABLE tool_revisions (tool_id TEXT, revision INTEGER, parent INTEGER, created_at TEXT, author_kind TEXT,
                                 author_slug TEXT, run_id TEXT, source_sha256 TEXT, note TEXT, PRIMARY KEY (tool_id, revision));
    """,
    # 4: operator requests and chat for the DJ agent (Agents FM 05): live state, not rebuilt by reindex()
    """
    CREATE TABLE requests (id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, text TEXT NOT NULL, song_ids TEXT,
                           state TEXT NOT NULL, messages TEXT NOT NULL DEFAULT '[]', result TEXT NOT NULL DEFAULT '{}',
                           error TEXT, requested_by TEXT, created_at REAL NOT NULL, started_at REAL, finished_at REAL);
    CREATE TABLE chat_messages (id INTEGER PRIMARY KEY AUTOINCREMENT, role TEXT NOT NULL, text TEXT NOT NULL,
                                at REAL NOT NULL, request_id INTEGER)
    """,
]


def _m5_soft_delete(conn: sqlite3.Connection) -> None:
    """5: soft delete of a song (deleted_at, deleted_by on the songs index). Idempotent: adds only missing columns.
    The authoritative copy is library/songs/<id>/meta.json; this is the index, rebuilt by reindex()."""
    have = {r[1] for r in conn.execute("PRAGMA table_info(songs)")}
    for col in ("deleted_at", "deleted_by"):
        if col not in have:
            conn.execute(f"ALTER TABLE songs ADD COLUMN {col} TEXT")


MIGRATIONS.append(_m5_soft_delete)
MIGRATIONS.append("""
    -- 6: audio-to-draft-song analysis jobs (card 4415bf3b): live state like render_jobs, not rebuilt by reindex()
    CREATE TABLE reverse_jobs (id INTEGER PRIMARY KEY AUTOINCREMENT, state TEXT NOT NULL, file TEXT NOT NULL, sha256 TEXT NOT NULL,
                               title TEXT NOT NULL, licence TEXT, licence_note TEXT, requested_by TEXT, created_at REAL NOT NULL,
                               started_at REAL, finished_at REAL, song_id TEXT, revision INTEGER, reason TEXT,
                               analysis TEXT, wall_time_s REAL)
""")
MIGRATIONS.append("""
    -- 7: the song editor's chat (card 4445bf3b P2): one row per message of a song's conversation, and an operator row is also the turn
    -- (state queued, working, done, failed, unavailable). Live state like requests, not rebuilt by reindex()
    CREATE TABLE edit_messages (id INTEGER PRIMARY KEY AUTOINCREMENT, song_id TEXT NOT NULL, role TEXT NOT NULL, text TEXT NOT NULL,
                                at REAL NOT NULL, state TEXT, base_revision INTEGER, attachments TEXT NOT NULL DEFAULT '[]', error TEXT);
    CREATE INDEX edit_messages_song ON edit_messages(song_id, id)
""")
INDEX_TABLES = ("songs", "revisions", "clearance", "lineups", "tools", "tool_revisions")


def open_db(path: Path) -> sqlite3.Connection:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=30, check_same_thread=False, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=30000")
    conn.execute("PRAGMA synchronous=NORMAL")
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    for i, sql in enumerate(MIGRATIONS[version:], start=version + 1):
        conn.execute("BEGIN IMMEDIATE")
        try:
            if callable(sql):
                sql(conn)
            else:
                for stmt in [s for s in sql.split(";") if s.strip()]:
                    conn.execute(stmt)
            conn.execute(f"PRAGMA user_version={i}")
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
    return conn


def reindex(conn: sqlite3.Connection, lib) -> dict:
    """Drop and rebuild the index tables from library/. Returns row counts."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        for t in INDEX_TABLES:
            conn.execute(f"DELETE FROM {t}")
        for sid in lib.song_ids():
            m = lib.meta(sid) or {}
            conn.execute("INSERT INTO songs(id,title,engine,current_revision,archived,created_at,created_by,deleted_at,deleted_by)"
                         " VALUES (?,?,?,?,?,?,?,?,?)",
                         (sid, m.get("title"), m.get("engine"), m.get("current_revision"),
                          int(bool(m.get("archived"))), m.get("created_at"), json.dumps(m.get("created_by"), sort_keys=True),
                          m.get("deleted_at"), m.get("deleted_by")))
            for rev in lib.revisions(sid):
                r = lib.revision_info(sid, rev) or {}
                a, p = r.get("author", {}), r.get("provenance", {})
                conn.execute("INSERT INTO revisions VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                             (sid, rev, r.get("parent"), r.get("created_at"), a.get("kind"), a.get("slug"),
                              a.get("run_id"), p.get("kind"), p.get("source_url"), p.get("licence"),
                              r.get("source_sha256"), json.dumps(r.get("seed")),
                              json.dumps(r.get("params"), sort_keys=True), r.get("note")))
            for seq, e in enumerate(lib.clearance_events(sid)):
                conn.execute("INSERT INTO clearance VALUES (?,?,?,?,?,?,?,?)",
                             (sid, seq, e["revision"], e["action"], e["source_sha256"], e["by"], e["at"], e.get("note")))
        for tid in lib.tool_ids():
            m = lib.tool_meta(tid) or {}
            conn.execute("INSERT INTO tools VALUES (?,?,?,?,?)",
                         (tid, m.get("title"), m.get("current_revision"), m.get("created_at"), json.dumps(m.get("created_by"), sort_keys=True)))
            for rev in lib.tool_revisions(tid):
                r = lib.tool_revision_info(tid, rev) or {}
                a = r.get("author", {})
                conn.execute("INSERT INTO tool_revisions VALUES (?,?,?,?,?,?,?,?,?)",
                             (tid, rev, r.get("parent"), r.get("created_at"), a.get("kind"), a.get("slug"), a.get("run_id"),
                              r.get("source_sha256"), r.get("note")))
        for slug in lib.lineup_slugs():
            d = lib.load_lineup(slug) or {}
            conn.execute("INSERT INTO lineups VALUES (?,?,?,?,?,?)",
                         (slug, d.get("name"), d.get("author"), d.get("created"), d.get("updated"),
                          json.dumps(d.get("entries"), sort_keys=True)))
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    return {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in INDEX_TABLES}


def index_deleted(conn: sqlite3.Connection, song_id: str, meta: dict) -> None:
    """Mirror a soft delete or restore, or a revision delete moving current_revision (meta.json is the truth) into the songs index."""
    conn.execute("UPDATE songs SET deleted_at=?, deleted_by=?, current_revision=? WHERE id=?",
                 (meta.get("deleted_at"), meta.get("deleted_by"), meta.get("current_revision"), song_id))


def dump(conn: sqlite3.Connection, tables=INDEX_TABLES) -> dict:
    """Deterministic content of the given tables, for equality checks."""
    return {t: [tuple(r) for r in conn.execute(f"SELECT * FROM {t} ORDER BY 1,2,3,4")] for t in tables}


def kv_get(conn: sqlite3.Connection, key: str, default=None):
    row = conn.execute("SELECT value FROM kv WHERE key=?", (key,)).fetchone()
    return json.loads(row[0]) if row else default


def kv_set(conn: sqlite3.Connection, key: str, value) -> None:
    conn.execute("INSERT INTO kv(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                 (key, json.dumps(value)))
