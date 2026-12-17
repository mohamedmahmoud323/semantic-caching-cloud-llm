"""SQLite persistence for cache entries.

A namespace isolates one experimental arm and run. A scope isolates answers by
model configuration, system prompt and context (see fingerprint.py).
Entries carry no dataset labels: the cache cannot see ground truth.
"""

import sqlite3
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

SCHEMA_VERSION = 2

_SCHEMA = """
CREATE TABLE IF NOT EXISTS entries (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    namespace       TEXT    NOT NULL,
    scope           TEXT    NOT NULL,
    key             TEXT    NOT NULL,
    query           TEXT    NOT NULL,
    source_query_id TEXT    NOT NULL,
    response        TEXT    NOT NULL,
    llm_model       TEXT    NOT NULL,
    input_tokens    INTEGER NOT NULL,
    output_tokens   INTEGER NOT NULL,
    embedding       BLOB,
    embedding_model TEXT,
    created_at      TEXT    NOT NULL,
    UNIQUE (namespace, scope, key)
)
"""


class SchemaMismatch(RuntimeError):
    pass


@dataclass(frozen=True)
class CacheEntry:
    id: int
    namespace: str
    scope: str
    key: str
    query: str
    source_query_id: str
    response: str
    llm_model: str
    input_tokens: int
    output_tokens: int
    embedding: np.ndarray | None
    embedding_model: str | None
    created_at: str = ""


class SQLiteStore:
    def __init__(self, path: Path | str):
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        # The service may call from several threads; the lock serialises access.
        self._lock = threading.Lock()
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        try:
            self._migrate(path)
        except Exception:
            self._db.close()
            raise

    def _migrate(self, path) -> None:
        with self._lock, self._db:
            version = self._db.execute("PRAGMA user_version").fetchone()[0]
            exists = self._db.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'entries'"
            ).fetchone()
            if exists and version != SCHEMA_VERSION:
                if self._db.execute("SELECT COUNT(*) FROM entries").fetchone()[0]:
                    raise SchemaMismatch(f"{path} holds entries in an old schema; delete it")
                self._db.execute("DROP TABLE entries")
            self._db.execute(_SCHEMA)
            self._db.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")

    def close(self) -> None:
        self._db.close()

    def ping(self) -> bool:
        with self._lock:
            return self._db.execute("SELECT 1").fetchone()[0] == 1

    def add(
        self,
        *,
        namespace: str,
        scope: str,
        key: str,
        query: str,
        source_query_id: str,
        response: str,
        llm_model: str,
        input_tokens: int,
        output_tokens: int,
        embedding: np.ndarray | None = None,
        embedding_model: str | None = None,
    ) -> int:
        """Insert an entry; if the key already exists, keep the first and return its id."""
        blob = None if embedding is None else np.asarray(embedding, dtype=np.float32).tobytes()
        with self._lock, self._db:
            self._db.execute(
                "INSERT OR IGNORE INTO entries (namespace, scope, key, query, source_query_id,"
                " response, llm_model, input_tokens, output_tokens, embedding, embedding_model,"
                " created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (namespace, scope, key, query, source_query_id, response, llm_model,
                 input_tokens, output_tokens, blob, embedding_model,
                 datetime.now(timezone.utc).isoformat()),
            )
            row = self._db.execute(
                "SELECT id FROM entries WHERE namespace = ? AND scope = ? AND key = ?",
                (namespace, scope, key),
            ).fetchone()
        return row["id"]

    def get(self, entry_id: int) -> CacheEntry | None:
        return self._one("SELECT * FROM entries WHERE id = ?", (entry_id,))

    def get_by_key(self, namespace: str, scope: str, key: str) -> CacheEntry | None:
        return self._one(
            "SELECT * FROM entries WHERE namespace = ? AND scope = ? AND key = ?",
            (namespace, scope, key),
        )

    def entries(self, namespace: str, scope: str | None = None) -> list[CacheEntry]:
        """Entries in insertion order (used to rebuild an index)."""
        sql, params = "SELECT * FROM entries WHERE namespace = ?", [namespace]
        if scope is not None:
            sql, params = sql + " AND scope = ?", params + [scope]
        with self._lock:
            rows = self._db.execute(sql + " ORDER BY id", params).fetchall()
        return [self._to_entry(row) for row in rows]

    def search(
        self,
        namespace: str,
        text: str = "",
        scope: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[CacheEntry], int]:
        """Newest first; `text` matches the question or the answer. Returns (page, total)."""
        where, params = "namespace = ?", [namespace]
        if text:
            pattern = "%" + text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
            where += " AND (query LIKE ? ESCAPE '\\' OR response LIKE ? ESCAPE '\\')"
            params += [pattern, pattern]
        if scope is not None:
            where, params = where + " AND scope = ?", params + [scope]
        with self._lock:
            total = self._db.execute(f"SELECT COUNT(*) FROM entries WHERE {where}", params)
            total = total.fetchone()[0]
            rows = self._db.execute(
                f"SELECT * FROM entries WHERE {where} ORDER BY id DESC LIMIT ? OFFSET ?",
                params + [limit, offset],
            ).fetchall()
        return [self._to_entry(row) for row in rows], total

    def delete(self, entry_id: int) -> None:
        with self._lock, self._db:
            self._db.execute("DELETE FROM entries WHERE id = ?", (entry_id,))

    def clear(self, namespace: str) -> None:
        with self._lock, self._db:
            self._db.execute("DELETE FROM entries WHERE namespace = ?", (namespace,))

    def _one(self, sql, params):
        with self._lock:
            row = self._db.execute(sql, params).fetchone()
        return None if row is None else self._to_entry(row)

    @staticmethod
    def _to_entry(row) -> CacheEntry:
        values = {name: row[name] for name in CacheEntry.__dataclass_fields__}
        if values["embedding"] is not None:
            values["embedding"] = np.frombuffer(values["embedding"], dtype=np.float32).copy()
        return CacheEntry(**values)
