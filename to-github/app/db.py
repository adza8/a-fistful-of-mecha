"""SQLite storage: item aliases, search history and file provenance."""
from __future__ import annotations

import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone

from .config import DB_PATH, ensure_dirs

_lock = threading.Lock()

SCHEMA = """
CREATE TABLE IF NOT EXISTS items (
    id         INTEGER PRIMARY KEY,
    english    TEXT NOT NULL UNIQUE COLLATE NOCASE,
    japanese   TEXT,
    shortname  TEXT,
    variant    TEXT,
    category   TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS searches (
    id        INTEGER PRIMARY KEY,
    ts        TEXT NOT NULL,
    item_id   INTEGER REFERENCES items(id),
    english   TEXT NOT NULL,
    japanese  TEXT,
    options   TEXT
);
CREATE TABLE IF NOT EXISTS files (
    id          INTEGER PRIMARY KEY,
    path        TEXT NOT NULL UNIQUE,
    category    TEXT NOT NULL,
    item_id     INTEGER REFERENCES items(id),
    kind        TEXT NOT NULL,          -- image | clip
    source      TEXT,                   -- adapter name, e.g. hlj, youtube
    source_url  TEXT,                   -- the exact image URL / video URL
    page_url    TEXT,                   -- product page / post the image came from
    video_id    TEXT,
    start_s     REAL,
    end_s       REAL,
    muted       INTEGER,
    width       INTEGER,
    height      INTEGER,
    phash       TEXT,
    bytes       INTEGER,
    saved_at    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS files_phash ON files(phash);
CREATE INDEX IF NOT EXISTS files_source_url ON files(source_url);
"""


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _connect() -> sqlite3.Connection:
    ensure_dirs()
    con = sqlite3.connect(DB_PATH, check_same_thread=False)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    return con


_con: sqlite3.Connection | None = None


def con() -> sqlite3.Connection:
    global _con
    if _con is None:
        _con = _connect()
        _con.executescript(SCHEMA)
        cols = {r[1] for r in _con.execute("PRAGMA table_info(items)")}
        if "sources" not in cols:   # added later: the photo sources picked for this item (JSON list)
            _con.execute("ALTER TABLE items ADD COLUMN sources TEXT")
        if "series" not in cols:    # added later: series name (used by Settei Dreams)
            _con.execute("ALTER TABLE items ADD COLUMN series TEXT")
        _con.commit()
    return _con


@contextmanager
def tx():
    with _lock:
        c = con()
        try:
            yield c
            c.commit()
        except Exception:
            c.rollback()
            raise


def rows(sql: str, params: tuple = ()) -> list[dict]:
    with _lock:
        return [dict(r) for r in con().execute(sql, params).fetchall()]


# ---- items / aliases -------------------------------------------------------

def upsert_item(english: str, japanese: str | None, shortname: str | None,
                variant: str | None, category: str | None, sources: str | None = None,
                series: str | None = None) -> int:
    english = english.strip()
    with tx() as c:
        row = c.execute("SELECT id, japanese, shortname, variant, category, sources, series FROM items WHERE english = ?",
                        (english,)).fetchone()
        if row:
            # Only overwrite fields the user actually filled in this time.
            c.execute(
                "UPDATE items SET japanese=?, shortname=?, variant=?, category=?, sources=?, series=?, updated_at=? WHERE id=?",
                (japanese or row["japanese"], shortname or row["shortname"], variant or row["variant"],
                 category or row["category"], sources or row["sources"], series or row["series"], now(), row["id"]),
            )
            return row["id"]
        cur = c.execute(
            "INSERT INTO items(english, japanese, shortname, variant, category, sources, series, created_at, updated_at)"
            " VALUES (?,?,?,?,?,?,?,?,?)",
            (english, japanese or None, shortname or None, variant or None, category or None, sources,
             series or None, now(), now()),
        )
        return cur.lastrowid


def set_japanese(item_english: str, japanese: str) -> None:
    with tx() as c:
        c.execute("UPDATE items SET japanese=?, updated_at=? WHERE english=?", (japanese, now(), item_english))


def search_items(prefix: str, limit: int = 12) -> list[dict]:
    like = f"%{prefix.strip()}%"
    return rows(
        "SELECT * FROM items WHERE english LIKE ? OR japanese LIKE ? OR shortname LIKE ?"
        " ORDER BY updated_at DESC LIMIT ?",
        (like, like, like, limit),
    )


def log_search(item_id: int, english: str, japanese: str | None, options: str) -> None:
    with tx() as c:
        c.execute("INSERT INTO searches(ts, item_id, english, japanese, options) VALUES (?,?,?,?,?)",
                  (now(), item_id, english, japanese, options))


# ---- files -----------------------------------------------------------------

def log_file(**f) -> None:
    f.setdefault("saved_at", now())
    cols = ",".join(f)
    marks = ",".join("?" for _ in f)
    with tx() as c:
        c.execute(f"INSERT OR REPLACE INTO files({cols}) VALUES ({marks})", tuple(f.values()))


def already_saved_urls(urls: list[str]) -> set[str]:
    if not urls:
        return set()
    out: set[str] = set()
    for i in range(0, len(urls), 500):
        chunk = urls[i:i + 500]
        marks = ",".join("?" for _ in chunk)
        out |= {r["source_url"] for r in rows(f"SELECT source_url FROM files WHERE source_url IN ({marks})",
                                               tuple(chunk))}
    return out


def saved_phashes() -> list[str]:
    return [r["phash"] for r in rows("SELECT DISTINCT phash FROM files WHERE phash IS NOT NULL")]
