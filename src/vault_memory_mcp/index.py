"""SQLite FTS5 indexing, query sanitization, incremental sync, and backlink lookup."""

from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path
from typing import Any, Self

from vault_memory_mcp.errors import ERR_CONFLICT, ERR_INVALID_INPUT, VaultMemoryError
from vault_memory_mcp.vault import (
    NOTE_TYPE_FOLDERS,
    NoteRecord,
    iter_vault_note_entries,
    load_note_file,
    utc_now_iso,
    validate_note_type,
)

DEFAULT_DB_FILENAME = ".vault_memory_index.sqlite3"

STOPWORDS: frozenset[str] = frozenset(
    {
        "a",
        "about",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "been",
        "being",
        "but",
        "by",
        "did",
        "do",
        "does",
        "for",
        "from",
        "had",
        "has",
        "have",
        "he",
        "her",
        "his",
        "how",
        "i",
        "if",
        "in",
        "into",
        "is",
        "it",
        "its",
        "not",
        "of",
        "on",
        "or",
        "our",
        "she",
        "so",
        "such",
        "that",
        "the",
        "their",
        "them",
        "then",
        "there",
        "these",
        "they",
        "this",
        "those",
        "to",
        "was",
        "we",
        "were",
        "what",
        "when",
        "where",
        "which",
        "who",
        "why",
        "will",
        "with",
        "you",
        "your",
        # Spanish stopwords
        "al",
        "como",
        "con",
        "contra",
        "cual",
        "cuando",
        "de",
        "del",
        "desde",
        "donde",
        "el",
        "ella",
        "ellas",
        "ellos",
        "en",
        "entre",
        "era",
        "es",
        "esa",
        "esas",
        "ese",
        "eso",
        "esos",
        "esta",
        "estaba",
        "estado",
        "estan",
        "están",
        "estas",
        "este",
        "esto",
        "estos",
        "fue",
        "fueron",
        "ha",
        "hacia",
        "han",
        "hasta",
        "hay",
        "la",
        "las",
        "le",
        "les",
        "lo",
        "los",
        "mas",
        "más",
        "me",
        "mi",
        "mis",
        "muy",
        "ni",
        "nos",
        "o",
        "para",
        "pero",
        "por",
        "porque",
        "que",
        "qué",
        "quien",
        "quién",
        "se",
        "sea",
        "ser",
        "si",
        "sí",
        "sin",
        "sobre",
        "son",
        "su",
        "sus",
        "tambien",
        "también",
        "te",
        "tiene",
        "tienen",
        "tu",
        "tus",
        "un",
        "una",
        "unas",
        "uno",
        "unos",
        "y",
        "ya",
    }
)

_TOKEN_RE = re.compile(r"\w+", flags=re.UNICODE)


def extract_query_tokens(raw_text: str, *, strip_stopwords: bool = True) -> list[str]:
    """Extract deduplicated Unicode word tokens (preserving underscores)."""
    if not isinstance(raw_text, str) or not raw_text.strip():
        return []

    raw_tokens = [
        tok for tok in _TOKEN_RE.findall(raw_text) if any(ch.isalnum() for ch in tok)
    ]
    if not raw_tokens:
        return []

    seen: set[str] = set()
    deduped: list[str] = []
    for tok in raw_tokens:
        key = tok.lower()
        if key not in seen:
            seen.add(key)
            deduped.append(tok)

    if strip_stopwords:
        non_stop = [tok for tok in deduped if tok.lower() not in STOPWORDS]
        if non_stop:
            return non_stop
    return deduped


def sanitize_fts_query(raw_query: str) -> str:
    """Convert any raw user query into a safe FTS5 MATCH expression."""
    tokens = extract_query_tokens(raw_query, strip_stopwords=True)
    if not tokens:
        return ""
    return " OR ".join(f'"{tok}"' for tok in tokens)


def _build_snippet(body: str, tokens: list[str], snippet_chars: int) -> str:
    """Extract a bounded plain-text snippet centered near the first matching token."""
    max_len = max(0, int(snippet_chars))
    if max_len == 0:
        return ""

    collapsed = re.sub(r"\s+", " ", body).strip()
    if not collapsed:
        return ""

    if len(collapsed) <= max_len:
        if len(body.strip()) <= max_len:
            return collapsed
        return collapsed

    lowered = collapsed.lower()
    hit_pos = -1
    for tok in tokens:
        idx = lowered.find(tok.lower())
        if idx != -1 and (hit_pos == -1 or idx < hit_pos):
            hit_pos = idx

    if hit_pos == -1:
        if max_len <= 3:
            return collapsed[:max_len]
        return collapsed[: max_len - 3].rstrip() + "..."

    prefix_ctx = max_len // 3
    start = max(0, hit_pos - prefix_ctx)
    if start > 0:
        space_after = collapsed.find(" ", start)
        if space_after != -1 and space_after < hit_pos:
            start = space_after + 1

    need_leading_ellipsis = start > 0
    budget = max_len - (3 if need_leading_ellipsis else 0)
    end = start + budget
    need_trailing_ellipsis = end < len(collapsed)
    if need_trailing_ellipsis:
        budget = max(1, budget - 3)
        end = start + budget

    chunk = collapsed[start:end].strip()
    if need_leading_ellipsis:
        chunk = "..." + chunk
    if need_trailing_ellipsis:
        chunk = chunk.rstrip() + "..."

    if len(chunk) > max_len:
        return chunk[:max_len]
    return chunk


class VaultIndex:
    """SQLite FTS5 index backed by notes_meta, notes_fts, and index_state tables."""

    def __init__(self, vault_root: Path | str, db_path: Path | str | None = None) -> None:
        self.vault_root = Path(vault_root).resolve()
        self.db_path = (
            Path(db_path).resolve()
            if db_path is not None
            else (self.vault_root / DEFAULT_DB_FILENAME)
        )
        self._conn: sqlite3.Connection | None = None
        self.last_sync_errors: list[dict[str, str]] = []
        self.last_sync_duplicate_ids: dict[str, list[str]] = {}

    def __enter__(self) -> Self:
        self._ensure_conn()
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        self.close()

    def close(self) -> None:
        """Close the underlying SQLite connection if open."""
        if self._conn is not None:
            self._conn.close()
            self._conn = None

    def _ensure_conn(self) -> sqlite3.Connection:
        if self._conn is None:
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
            conn = sqlite3.connect(str(self.db_path))
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA busy_timeout = 5000")
            conn.execute("PRAGMA journal_mode = WAL")
            conn.execute("PRAGMA synchronous = NORMAL")
            conn.execute("PRAGMA temp_store = MEMORY")
            self._init_schema(conn)
            self._conn = conn
        return self._conn

    @staticmethod
    def _init_schema(conn: sqlite3.Connection) -> None:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS notes_meta (
                id TEXT PRIMARY KEY,
                path TEXT NOT NULL UNIQUE,
                type TEXT NOT NULL,
                title TEXT NOT NULL,
                status TEXT NOT NULL,
                tags_json TEXT NOT NULL,
                aliases_json TEXT NOT NULL,
                outgoing_links_json TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                sha256 TEXT NOT NULL,
                mtime_ns INTEGER NOT NULL,
                size_bytes INTEGER NOT NULL
            );

            CREATE VIRTUAL TABLE IF NOT EXISTS notes_fts USING fts5(
                id UNINDEXED,
                title,
                aliases,
                tags,
                body,
                tokenize="porter unicode61 tokenchars '_'"
            );

            CREATE TABLE IF NOT EXISTS index_state (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
            """
        )
        conn.commit()

    def _set_last_sync(self, conn: sqlite3.Connection, timestamp: str) -> None:
        conn.execute(
            """
            INSERT INTO index_state(key, value) VALUES ('last_sync_at', ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value
            """,
            (timestamp,),
        )

    def _upsert_record_in_tx(
        self,
        conn: sqlite3.Connection,
        record: NoteRecord,
        *,
        reject_duplicate_id_path: bool = False,
    ) -> None:
        # Remove any stale entry that previously occupied the same file path under a different id.
        stale_by_path = conn.execute(
            "SELECT id FROM notes_meta WHERE path = ? AND id != ?",
            (record.rel_path, record.id),
        ).fetchone()
        if stale_by_path is not None:
            old_id = stale_by_path["id"]
            conn.execute("DELETE FROM notes_fts WHERE id = ?", (old_id,))
            conn.execute("DELETE FROM notes_meta WHERE id = ?", (old_id,))

        if reject_duplicate_id_path:
            conflict_by_id = conn.execute(
                "SELECT path FROM notes_meta WHERE id = ? AND path != ?",
                (record.id, record.rel_path),
            ).fetchone()
            if conflict_by_id is not None:
                raise VaultMemoryError(
                    ERR_CONFLICT,
                    (
                        f"Duplicate note id {record.id!r} in {record.rel_path}; "
                        f"already indexed at {conflict_by_id['path']}."
                    ),
                    {
                        "note_id": record.id,
                        "path": record.rel_path,
                        "existing_path": conflict_by_id["path"],
                    },
                )

        conn.execute(
            """
            INSERT INTO notes_meta(
                id, path, type, title, status,
                tags_json, aliases_json, outgoing_links_json,
                updated_at, sha256, mtime_ns, size_bytes
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                path = excluded.path,
                type = excluded.type,
                title = excluded.title,
                status = excluded.status,
                tags_json = excluded.tags_json,
                aliases_json = excluded.aliases_json,
                outgoing_links_json = excluded.outgoing_links_json,
                updated_at = excluded.updated_at,
                sha256 = excluded.sha256,
                mtime_ns = excluded.mtime_ns,
                size_bytes = excluded.size_bytes
            """,
            (
                record.id,
                record.rel_path,
                record.note_type,
                record.title,
                record.status,
                json.dumps(record.tags, ensure_ascii=False),
                json.dumps(record.aliases, ensure_ascii=False),
                json.dumps(record.outgoing_links, ensure_ascii=False),
                record.updated_at,
                record.sha256,
                record.mtime_ns,
                record.size_bytes,
            ),
        )
        conn.execute("DELETE FROM notes_fts WHERE id = ?", (record.id,))
        conn.execute(
            "INSERT INTO notes_fts(id, title, aliases, tags, body) VALUES (?, ?, ?, ?, ?)",
            (
                record.id,
                record.title,
                " ".join(record.aliases),
                " ".join(record.tags),
                record.body,
            ),
        )

    def upsert_record(self, record: NoteRecord) -> None:
        """Immediately insert or update a single NoteRecord in the index."""
        conn = self._ensure_conn()
        with conn:
            self._upsert_record_in_tx(conn, record)
            self._set_last_sync(conn, utc_now_iso())

    def _sanitize_sync_error(self, message: str, file_path: Path, rel_path: str) -> str:
        """Replace absolute file or vault root paths in sync error messages."""
        sanitized = message
        file_variants = dict.fromkeys(
            (str(file_path), str(file_path).replace("\\", "\\\\"), file_path.as_posix())
        )
        for variant in sorted(file_variants, key=len, reverse=True):
            if variant and variant in sanitized:
                sanitized = sanitized.replace(variant, rel_path)
        root_variants = dict.fromkeys(
            (
                str(self.vault_root),
                str(self.vault_root).replace("\\", "\\\\"),
                self.vault_root.as_posix(),
            )
        )
        for variant in sorted(root_variants, key=len, reverse=True):
            if variant and variant in sanitized:
                sanitized = sanitized.replace(variant, "<vault>")
        return sanitized

    def sync(self) -> dict[str, Any]:
        """Incrementally synchronize the index with Markdown notes in the four vault folders."""
        conn = self._ensure_conn()
        existing_rows = conn.execute(
            "SELECT id, path, sha256, mtime_ns, size_bytes FROM notes_meta"
        ).fetchall()
        by_path: dict[str, sqlite3.Row] = {row["path"]: row for row in existing_rows}

        disk_entries = iter_vault_note_entries(self.vault_root)
        disk_rel_paths: dict[str, tuple[Path, int, int]] = {
            rel_path: (path, mtime_ns, size_bytes)
            for path, rel_path, mtime_ns, size_bytes in disk_entries
        }
        has_last_sync = (
            conn.execute("SELECT 1 FROM index_state WHERE key = 'last_sync_at'").fetchone()
            is not None
        )

        removed_count = 0
        indexed_count = 0
        skipped_count = 0
        metadata_touched = False
        skipped_errors: list[dict[str, str]] = []
        duplicate_ids_sets: dict[str, set[str]] = {}

        with conn:
            for rel_path, row in by_path.items():
                if rel_path not in disk_rel_paths:
                    conn.execute("DELETE FROM notes_fts WHERE id = ?", (row["id"],))
                    conn.execute("DELETE FROM notes_meta WHERE id = ?", (row["id"],))
                    removed_count += 1

            for rel_path, (file_path, mtime_ns, size_bytes) in disk_rel_paths.items():
                existing = by_path.get(rel_path)
                try:
                    if (
                        existing is not None
                        and existing["mtime_ns"] == mtime_ns
                        and existing["size_bytes"] == size_bytes
                    ):
                        skipped_count += 1
                        continue

                    if existing is not None:
                        # Only re-parse if raw bytes actually changed (handles metadata-only touch).
                        from vault_memory_mcp.vault import compute_file_sha256

                        current_sha = compute_file_sha256(file_path)
                        if current_sha == existing["sha256"]:
                            conn.execute(
                                "UPDATE notes_meta SET mtime_ns = ?, size_bytes = ? WHERE id = ?",
                                (mtime_ns, size_bytes, existing["id"]),
                            )
                            metadata_touched = True
                            skipped_count += 1
                            continue

                    record = load_note_file(self.vault_root, file_path)
                    self._upsert_record_in_tx(conn, record, reject_duplicate_id_path=True)
                    indexed_count += 1
                except (VaultMemoryError, UnicodeDecodeError, OSError) as exc:
                    if (
                        isinstance(exc, VaultMemoryError)
                        and exc.code == ERR_CONFLICT
                        and "existing_path" in exc.details
                    ):
                        dup_id = str(exc.details["note_id"])
                        existing_rel = str(exc.details["existing_path"])
                        duplicate_ids_sets.setdefault(dup_id, set()).update(
                            (existing_rel, rel_path)
                        )
                    if existing is not None:
                        conn.execute("DELETE FROM notes_fts WHERE id = ?", (existing["id"],))
                        conn.execute("DELETE FROM notes_meta WHERE id = ?", (existing["id"],))
                        removed_count += 1
                    raw_msg = exc.message if isinstance(exc, VaultMemoryError) else str(exc)
                    msg = self._sanitize_sync_error(raw_msg, file_path, rel_path)
                    skipped_errors.append({"path": rel_path, "error": msg})

            if indexed_count > 0 or removed_count > 0 or metadata_touched or not has_last_sync:
                self._set_last_sync(conn, utc_now_iso())

        self.last_sync_errors = skipped_errors
        self.last_sync_duplicate_ids = {
            nid: sorted(paths) for nid, paths in duplicate_ids_sets.items()
        }
        summary: dict[str, Any] = {
            "indexed": indexed_count,
            "skipped": skipped_count,
            "removed": removed_count,
            "total": len(disk_rel_paths),
        }
        if skipped_errors:
            summary["skipped_errors"] = skipped_errors
        return summary

    def total_indexed(self, *, status: str | None = None) -> int:
        """Return total number of indexed notes, optionally filtered by status."""
        conn = self._ensure_conn()
        if status is None or status == "all":
            row = conn.execute("SELECT COUNT(*) AS cnt FROM notes_meta").fetchone()
        else:
            row = conn.execute(
                "SELECT COUNT(*) AS cnt FROM notes_meta WHERE status = ?", (status,)
            ).fetchone()
        return int(row["cnt"]) if row is not None else 0

    def search(
        self,
        query: str,
        *,
        note_type: str | None = None,
        tags: list[str] | None = None,
        status: str = "active",
        limit: int = 5,
        snippet_chars: int = 240,
    ) -> list[dict[str, Any]]:
        """Search indexed notes using sanitized FTS5 queries and weighted BM25 ranking."""
        if note_type is not None:
            validate_note_type(note_type)
        if status not in ("active", "archived", "all"):
            raise VaultMemoryError(
                ERR_INVALID_INPUT,
                f"Invalid status filter {status!r}. Expected 'active', 'archived', or 'all'.",
                {"status": status},
            )

        effective_limit = max(1, int(limit))
        fts_query = sanitize_fts_query(query)
        if not fts_query:
            return []

        query_tokens = extract_query_tokens(query, strip_stopwords=True)
        required_tags = {t.strip().lower() for t in (tags or []) if t and t.strip()}

        where_clauses = ["notes_fts MATCH ?"]
        params: list[Any] = [fts_query]

        if status != "all":
            where_clauses.append("m.status = ?")
            params.append(status)
        if note_type is not None:
            where_clauses.append("m.type = ?")
            params.append(note_type)

        sql = f"""
            SELECT
                m.id,
                m.title,
                m.type,
                m.updated_at,
                m.tags_json,
                f.body,
                bm25(notes_fts, 0.0, 10.0, 8.0, 6.0, 1.0) AS raw_bm25
            FROM notes_fts AS f
            JOIN notes_meta AS m ON m.id = f.id
            WHERE {' AND '.join(where_clauses)}
            ORDER BY raw_bm25 ASC, m.updated_at DESC, m.id ASC
        """
        if not required_tags:
            sql += " LIMIT ?"
            params.append(effective_limit)

        conn = self._ensure_conn()
        rows = conn.execute(sql, params).fetchall()

        results: list[dict[str, Any]] = []
        for row in rows:
            if required_tags:
                note_tags_lower = {str(t).lower() for t in json.loads(row["tags_json"])}
                if not required_tags.issubset(note_tags_lower):
                    continue
            score = round(-float(row["raw_bm25"]), 4)
            if score == 0.0:
                score = 0.0
            results.append(
                {
                    "id": row["id"],
                    "title": row["title"],
                    "type": row["type"],
                    "score": score,
                    "updated_at": row["updated_at"],
                    "snippet": _build_snippet(row["body"], query_tokens, snippet_chars),
                }
            )
            if len(results) >= effective_limit:
                break

        return results

    def list_recent(
        self,
        *,
        note_type: str | None = None,
        tags: list[str] | None = None,
        status: str = "active",
        limit: int = 10,
        snippet_chars: int = 240,
    ) -> list[dict[str, Any]]:
        """List indexed notes ordered by updated_at descending with optional filters."""
        if note_type is not None:
            validate_note_type(note_type)
        if status not in ("active", "archived", "all"):
            raise VaultMemoryError(
                ERR_INVALID_INPUT,
                f"Invalid status filter {status!r}. Expected 'active', 'archived', or 'all'.",
                {"status": status},
            )

        effective_limit = max(1, int(limit))
        required_tags = {t.strip().lower() for t in (tags or []) if t and t.strip()}

        where_clauses: list[str] = []
        params: list[Any] = []
        if status != "all":
            where_clauses.append("m.status = ?")
            params.append(status)
        if note_type is not None:
            where_clauses.append("m.type = ?")
            params.append(note_type)

        where_sql = f"WHERE {' AND '.join(where_clauses)}" if where_clauses else ""
        sql = f"""
            SELECT
                m.id,
                m.title,
                m.type,
                m.status,
                m.updated_at,
                m.tags_json,
                f.body
            FROM notes_meta AS m
            JOIN notes_fts AS f ON f.id = m.id
            {where_sql}
            ORDER BY m.updated_at DESC, m.id ASC
        """
        if not required_tags:
            sql += " LIMIT ?"
            params.append(effective_limit)

        conn = self._ensure_conn()
        rows = conn.execute(sql, params).fetchall()

        results: list[dict[str, Any]] = []
        for row in rows:
            note_tags = [str(t) for t in json.loads(row["tags_json"])]
            if required_tags:
                note_tags_lower = {t.lower() for t in note_tags}
                if not required_tags.issubset(note_tags_lower):
                    continue
            results.append(
                {
                    "id": row["id"],
                    "title": row["title"],
                    "type": row["type"],
                    "status": row["status"],
                    "tags": note_tags,
                    "updated_at": row["updated_at"],
                    "snippet": _build_snippet(row["body"], [], snippet_chars),
                }
            )
            if len(results) >= effective_limit:
                break

        return results

    def get_note_meta(self, note_id: str) -> dict[str, Any] | None:
        """Fetch stored metadata for a single note_id from notes_meta."""
        conn = self._ensure_conn()
        row = conn.execute(
            """
            SELECT id, path, type, title, status, tags_json, aliases_json,
                   outgoing_links_json, updated_at, sha256
            FROM notes_meta
            WHERE id = ?
            """,
            (note_id,),
        ).fetchone()
        if row is None:
            return None
        return {
            "id": row["id"],
            "path": row["path"],
            "type": row["type"],
            "title": row["title"],
            "status": row["status"],
            "tags": json.loads(row["tags_json"]),
            "aliases": json.loads(row["aliases_json"]),
            "outgoing_links": json.loads(row["outgoing_links_json"]),
            "updated_at": row["updated_at"],
            "sha256": row["sha256"],
        }

    def get_backlinks(
        self,
        note_id: str,
        *,
        title: str | None = None,
        aliases: list[str] | None = None,
    ) -> list[str]:
        """Find IDs of notes whose outgoing wikilinks match note_id, title, or aliases."""
        conn = self._ensure_conn()
        target_keys: set[str] = {note_id.lower()}
        if title:
            target_keys.add(title.strip().lower())
        if aliases:
            target_keys.update(a.strip().lower() for a in aliases if a and a.strip())

        if title is None or aliases is None:
            meta = self.get_note_meta(note_id)
            if meta is not None:
                target_keys.add(str(meta["title"]).strip().lower())
                target_keys.update(str(a).strip().lower() for a in meta["aliases"])

        rows = conn.execute(
            "SELECT id, outgoing_links_json FROM notes_meta WHERE id != ? ORDER BY id ASC",
            (note_id,),
        ).fetchall()

        backlinks: list[str] = []
        for row in rows:
            outgoing = json.loads(row["outgoing_links_json"])
            outgoing_lower = {str(link).strip().lower() for link in outgoing}
            if target_keys & outgoing_lower:
                backlinks.append(row["id"])
        return backlinks

    def stats(self) -> dict[str, Any]:
        """Return index counts, per-type breakdown, DB file size, and last_sync_at."""
        conn = self._ensure_conn()
        status_rows = conn.execute(
            "SELECT status, COUNT(*) AS cnt FROM notes_meta GROUP BY status"
        ).fetchall()
        status_counts = {row["status"]: int(row["cnt"]) for row in status_rows}

        by_type: dict[str, int] = {note_type: 0 for note_type in NOTE_TYPE_FOLDERS}
        type_rows = conn.execute(
            "SELECT type, COUNT(*) AS cnt FROM notes_meta GROUP BY type"
        ).fetchall()
        for row in type_rows:
            by_type[row["type"]] = int(row["cnt"])

        state_row = conn.execute(
            "SELECT value FROM index_state WHERE key = 'last_sync_at'"
        ).fetchone()
        db_size = self.db_path.stat().st_size if self.db_path.is_file() else 0

        return {
            "active_count": status_counts.get("active", 0),
            "archived_count": status_counts.get("archived", 0),
            "by_type": by_type,
            "db_size_bytes": db_size,
            "last_sync_at": state_row["value"] if state_row is not None else None,
        }
