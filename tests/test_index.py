"""Unit tests for vault_memory_mcp.index."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from vault_memory_mcp.errors import ERR_INVALID_INPUT, VaultMemoryError
from vault_memory_mcp.index import VaultIndex, sanitize_fts_query
from vault_memory_mcp.vault import atomic_write_text, resolve_note_path, serialize_note


def _write_note(
    vault_root: Path,
    *,
    note_id: str,
    note_type: str,
    title: str,
    body: str,
    status: str = "active",
    tags: list[str] | None = None,
    aliases: list[str] | None = None,
    updated_at: str = "2026-12-01T10:00:00Z",
    archived_at: str | None = None,
    archive_reason: str | None = None,
) -> Path:
    path = resolve_note_path(vault_root, note_type, note_id)
    text = serialize_note(
        note_id=note_id,
        note_type=note_type,
        title=title,
        status=status,
        tags=tags or [],
        aliases=aliases or [],
        updated_at=updated_at,
        body=body,
        archived_at=archived_at,
        archive_reason=archive_reason,
    )
    atomic_write_text(path, text)
    return path


@pytest.mark.parametrize(
    "raw_query",
    [
        "",
        "   ",
        "---",
        '"""',
        "''",
        "***",
        "((()))",
        "AND OR NOT NEAR",
        "NOT",
        "pgbouncer-tx-pool",
        "v2.4.1",
        "ERR_RATE_LIMIT AND (NOT foo:bar/baz* ^2)",
        "the and of or",
        "café-naïve:query_1",
    ],
)
def test_sanitize_fts_query_never_raises_operational_error(
    tmp_path: Path, raw_query: str
) -> None:
    _write_note(
        tmp_path,
        note_id="dec-fts",
        note_type="decision",
        title="ERR_RATE_LIMIT AND NOT NEAR OR pgbouncer-tx-pool v2.4.1",
        body="Testing café naïve query_1 with operators AND OR NOT NEAR.",
        tags=["rate-limit"],
        aliases=["tx pool"],
    )
    sanitized = sanitize_fts_query(raw_query)
    assert isinstance(sanitized, str)
    with VaultIndex(tmp_path) as idx:
        idx.sync()
        results = idx.search(raw_query)
        assert isinstance(results, list)


def test_sanitize_fts_query_rules() -> None:
    assert sanitize_fts_query("") == ""
    assert sanitize_fts_query("...---***") == ""
    assert sanitize_fts_query("ERR_RATE_LIMIT") == '"ERR_RATE_LIMIT"'
    assert sanitize_fts_query("pgbouncer-tx-pool") == '"pgbouncer" OR "tx" OR "pool"'
    # Stopwords stripped only when >=1 non-stopword remains
    assert sanitize_fts_query("the database AND lock") == '"database" OR "lock"'
    assert sanitize_fts_query("AND OR NOT") == '"AND" OR "OR" OR "NOT"'
    assert sanitize_fts_query("la base de datos para el vault") == '"base" OR "datos" OR "vault"'
    assert sanitize_fts_query("de la el") == '"de" OR "la" OR "el"'


def test_weighted_bm25_and_tie_breakers(tmp_path: Path) -> None:
    # Include background corpus notes so IDF > 0 (not clamped to 1e-6).
    for i in range(6):
        _write_note(
            tmp_path,
            note_id=f"bg-{i}",
            note_type="log",
            title=f"Background note {i}",
            body=f"Unrelated telemetry entry {i}.",
        )
    _write_note(
        tmp_path,
        note_id="n-body",
        note_type="log",
        title="Unrelated log",
        body="We observed pgbouncer latency spikes.",
        updated_at="2026-12-05T10:00:00Z",
    )
    _write_note(
        tmp_path,
        note_id="n-tags",
        note_type="decision",
        title="Unrelated decision",
        tags=["pgbouncer"],
        body="Short note.",
        updated_at="2026-12-05T10:00:00Z",
    )
    _write_note(
        tmp_path,
        note_id="n-alias",
        note_type="decision",
        title="Connection pooling choice",
        aliases=["pgbouncer"],
        body="Short note.",
        updated_at="2026-12-05T10:00:00Z",
    )
    _write_note(
        tmp_path,
        note_id="n-title",
        note_type="decision",
        title="Configure pgbouncer pooling",
        body="Short note.",
        updated_at="2026-12-01T10:00:00Z",
    )

    with VaultIndex(tmp_path) as idx:
        idx.sync()
        results = idx.search("pgbouncer", limit=10)
        assert [r["id"] for r in results] == ["n-title", "n-alias", "n-tags", "n-body"]
        assert all(r["score"] > 0 for r in results)

    # Verify tie-break order: updated_at DESC, id ASC for identical scores
    tie_dir = tmp_path / "ties"
    for nid, ts in [
        ("tie-b", "2026-12-01T10:00:00Z"),
        ("tie-a", "2026-12-01T10:00:00Z"),
        ("tie-newer", "2026-12-09T10:00:00Z"),
    ]:
        _write_note(
            tie_dir,
            note_id=nid,
            note_type="log",
            title="Identical match",
            body="Same exact token_tie_check text.",
            updated_at=ts,
        )
    _write_note(
        tie_dir,
        note_id="tie-bg1",
        note_type="log",
        title="Filler one",
        body="Unrelated.",
    )
    _write_note(
        tie_dir,
        note_id="tie-bg2",
        note_type="log",
        title="Filler two",
        body="Unrelated.",
    )
    _write_note(
        tie_dir,
        note_id="tie-bg3",
        note_type="log",
        title="Filler three",
        body="Unrelated.",
    )
    _write_note(
        tie_dir,
        note_id="tie-bg4",
        note_type="log",
        title="Filler four",
        body="Unrelated.",
    )
    with VaultIndex(tie_dir) as idx_tie:
        idx_tie.sync()
        tie_results = idx_tie.search("token_tie_check", limit=10)
        assert [r["id"] for r in tie_results] == ["tie-newer", "tie-a", "tie-b"]


def test_incremental_sync_and_deletion(tmp_path: Path) -> None:
    p1 = _write_note(
        tmp_path,
        note_id="proj-alpha",
        note_type="project",
        title="Helios Alpha",
        body="Initial body content.",
    )
    p2 = _write_note(
        tmp_path,
        note_id="log-beta",
        note_type="log",
        title="Beta log",
        body="Beta run details.",
    )

    with VaultIndex(tmp_path) as idx:
        s1 = idx.sync()
        assert s1 == {"indexed": 2, "skipped": 0, "removed": 0, "total": 2}

        s2 = idx.sync()
        assert s2 == {"indexed": 0, "skipped": 2, "removed": 0, "total": 2}

        # No-op sync still refreshes last_sync_at
        conn = idx._ensure_conn()
        with conn:
            conn.execute(
                "UPDATE index_state SET value = ? WHERE key = 'last_sync_at'",
                ("2020-01-01T00:00:00Z",),
            )
        assert idx.sync() == {"indexed": 0, "skipped": 2, "removed": 0, "total": 2}
        assert idx.stats()["last_sync_at"] != "2020-01-01T00:00:00Z"

        # Touch mtime without changing bytes -> should still skip re-parse
        stat = p1.stat()
        os.utime(p1, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000_000))
        s3 = idx.sync()
        assert s3 == {"indexed": 0, "skipped": 2, "removed": 0, "total": 2}

        # Modify content -> only p1 re-indexed
        _write_note(
            tmp_path,
            note_id="proj-alpha",
            note_type="project",
            title="Helios Alpha",
            body="Updated body with WAL_SYNC_MODE.",
        )
        s4 = idx.sync()
        assert s4 == {"indexed": 1, "skipped": 1, "removed": 0, "total": 2}
        assert len(idx.search("WAL_SYNC_MODE")) == 1

        # Delete p2 -> removed from index
        p2.unlink()
        s5 = idx.sync()
        assert s5 == {"indexed": 0, "skipped": 1, "removed": 1, "total": 1}
        assert idx.search("Beta") == []
        assert idx.stats()["last_sync_at"] is not None


def test_filters_snippets_and_backlinks(tmp_path: Path) -> None:
    long_body = ("prefix word " * 40) + "target_token_here " + ("suffix word " * 40)
    _write_note(
        tmp_path,
        note_id="dec-active",
        note_type="decision",
        title="Active Rate Limiter",
        aliases=["Rate Limit Policy"],
        tags=["Api", "Security"],
        body=long_body,
    )
    _write_note(
        tmp_path,
        note_id="dec-old",
        note_type="decision",
        title="Old Rate Limiter",
        status="archived",
        archived_at="2026-12-02T10:00:00Z",
        archive_reason="Superseded by dec-active",
        tags=["api"],
        body="target_token_here in archived note.",
    )
    _write_note(
        tmp_path,
        note_id="proj-gateway",
        note_type="project",
        title="API Gateway",
        body="Uses [[Rate Limit Policy]] for throttling.",
    )

    with VaultIndex(tmp_path) as idx:
        idx.sync()

        active_hits = idx.search("target_token_here", snippet_chars=120)
        assert [h["id"] for h in active_hits] == ["dec-active"]
        assert len(active_hits[0]["snippet"]) <= 120
        assert len(active_hits[0]["snippet"]) < len(long_body)

        archived_hits = idx.search("target_token_here", status="archived")
        assert [h["id"] for h in archived_hits] == ["dec-old"]

        all_hits = idx.search("target_token_here", status="all")
        assert {h["id"] for h in all_hits} == {"dec-active", "dec-old"}

        tag_hits = idx.search("target_token_here", tags=["API", "security"])
        assert [h["id"] for h in tag_hits] == ["dec-active"]

        assert idx.search("target_token_here", note_type="log") == []

        backlinks = idx.get_backlinks("dec-active")
        assert backlinks == ["proj-gateway"]

        with pytest.raises(VaultMemoryError) as exc_info:
            idx.search("target_token_here", status="invalid")
        assert exc_info.value.code == ERR_INVALID_INPUT


def test_list_recent_ordering_and_filters(tmp_path: Path) -> None:
    _write_note(
        tmp_path,
        note_id="log-older",
        note_type="log",
        title="Older Log",
        tags=["Backend", "SQLite"],
        body="First entry in chronological order.",
        updated_at="2026-12-01T10:00:00Z",
    )
    _write_note(
        tmp_path,
        note_id="log-newer",
        note_type="log",
        title="Newer Log",
        tags=["backend"],
        body="Most recent active log entry " + ("with extra context " * 20),
        updated_at="2026-12-22T05:30:00Z",
    )
    _write_note(
        tmp_path,
        note_id="pref-style",
        note_type="preference",
        title="Coding Style",
        tags=["style"],
        body="Keep notes atomic.",
        updated_at="2026-12-20T12:00:00Z",
    )
    _write_note(
        tmp_path,
        note_id="dec-archived",
        note_type="decision",
        title="Archived Decision",
        status="archived",
        archived_at="2026-12-22T06:00:00Z",
        archive_reason="Replaced",
        body="Old guidance.",
        updated_at="2026-12-22T06:00:00Z",
    )

    with VaultIndex(tmp_path) as idx:
        idx.sync()

        recent = idx.list_recent(limit=2, snippet_chars=60)
        assert [r["id"] for r in recent] == ["log-newer", "pref-style"]
        assert len(recent[0]["snippet"]) <= 60
        assert recent[0]["status"] == "active"
        assert recent[0]["tags"] == ["backend"]

        by_type = idx.list_recent(note_type="log")
        assert [r["id"] for r in by_type] == ["log-newer", "log-older"]

        by_tags = idx.list_recent(tags=["sqlite"])
        assert [r["id"] for r in by_tags] == ["log-older"]

        archived = idx.list_recent(status="archived")
        assert [r["id"] for r in archived] == ["dec-archived"]
        assert archived[0]["status"] == "archived"

        all_notes = idx.list_recent(status="all", limit=10)
        assert [r["id"] for r in all_notes] == [
            "dec-archived",
            "log-newer",
            "pref-style",
            "log-older",
        ]

        with pytest.raises(VaultMemoryError) as exc_info:
            idx.list_recent(status="invalid")
        assert exc_info.value.code == ERR_INVALID_INPUT


def test_sync_skips_malformed_notes_without_breaking_search(tmp_path: Path) -> None:
    _write_note(
        tmp_path,
        note_id="log-good",
        note_type="log",
        title="Valid Log Note",
        body="Healthy note searchable even with broken siblings.",
    )
    bad_file = tmp_path / "logs" / "manual-no-frontmatter.md"
    bad_file.write_text("# Just a plain Obsidian note\nNo YAML here.\n", encoding="utf-8")

    with VaultIndex(tmp_path) as idx:
        summary = idx.sync()
        assert summary["indexed"] == 1
        assert summary["total"] == 2
        assert len(summary["skipped_errors"]) == 1
        assert summary["skipped_errors"][0]["path"] == "logs/manual-no-frontmatter.md"

        hits = idx.search("Healthy note")
        assert [h["id"] for h in hits] == ["log-good"]


def test_sync_handles_id_rename_and_duplicate_id_across_files(tmp_path: Path) -> None:
    note_path = tmp_path / "decisions" / "dec-rename.md"
    note_path.parent.mkdir(parents=True, exist_ok=True)
    note_path.write_text(
        "---\n"
        "id: dec-old-id\n"
        "type: decision\n"
        "title: Renamed Note\n"
        "status: active\n"
        "tags: []\n"
        "aliases: []\n"
        "updated_at: '2026-12-01T10:00:00Z'\n"
        "---\n\n"
        "Unique rename body token.\n",
        encoding="utf-8",
    )

    with VaultIndex(tmp_path) as idx:
        s1 = idx.sync()
        assert s1["indexed"] == 1
        assert [h["id"] for h in idx.search("Unique rename body")] == ["dec-old-id"]

        # Rename id inside the same file path
        note_path.write_text(
            "---\n"
            "id: dec-new-id\n"
            "type: decision\n"
            "title: Renamed Note\n"
            "status: active\n"
            "tags: []\n"
            "aliases: []\n"
            "updated_at: '2026-12-02T10:00:00Z'\n"
            "---\n\n"
            "Unique rename body token updated.\n",
            encoding="utf-8",
        )
        s2 = idx.sync()
        assert s2["indexed"] == 1
        assert "skipped_errors" not in s2
        assert idx.get_note_meta("dec-old-id") is None
        assert [h["id"] for h in idx.search("Unique rename body")] == ["dec-new-id"]

        # Add a second file claiming the same id -> skipped_errors, no crash
        dup_path = tmp_path / "decisions" / "dec-duplicate-file.md"
        dup_path.write_text(
            "---\n"
            "id: dec-new-id\n"
            "type: decision\n"
            "title: Duplicate ID File\n"
            "status: active\n"
            "tags: []\n"
            "aliases: []\n"
            "updated_at: '2026-12-03T10:00:00Z'\n"
            "---\n\n"
            "Conflicting body.\n",
            encoding="utf-8",
        )
        s3 = idx.sync()
        assert len(s3["skipped_errors"]) == 1
        assert s3["skipped_errors"][0]["path"] == "decisions/dec-duplicate-file.md"
        assert idx.get_note_meta("dec-new-id")["path"] == "decisions/dec-rename.md"


def test_sync_removes_note_when_frontmatter_becomes_invalid_and_reindexes_on_fix(
    tmp_path: Path,
) -> None:
    note_path = _write_note(
        tmp_path,
        note_id="log-corrupt-later",
        note_type="log",
        title="Initially Valid Log",
        body="Unique corrupt_later_token body.",
    )

    with VaultIndex(tmp_path) as idx:
        s1 = idx.sync()
        assert s1 == {"indexed": 1, "skipped": 0, "removed": 0, "total": 1}
        assert [h["id"] for h in idx.search("corrupt_later_token")] == ["log-corrupt-later"]

        # Corrupt frontmatter with an invalid status
        note_path.write_text(
            "---\n"
            "id: log-corrupt-later\n"
            "type: log\n"
            "title: Initially Valid Log\n"
            "status: archivd\n"
            "tags: []\n"
            "aliases: []\n"
            "updated_at: '2026-12-02T10:00:00Z'\n"
            "---\n\n"
            "Unique corrupt_later_token body.\n",
            encoding="utf-8",
        )
        s2 = idx.sync()
        assert s2["removed"] == 1
        assert len(s2["skipped_errors"]) == 1
        err_entry = s2["skipped_errors"][0]
        assert err_entry["path"] == "logs/log-corrupt-later.md"
        assert "logs/log-corrupt-later.md" in err_entry["error"]
        assert str(tmp_path) not in err_entry["error"]
        assert tmp_path.as_posix() not in err_entry["error"]
        assert idx.search("corrupt_later_token", status="all") == []
        conn = idx._ensure_conn()
        assert (
            conn.execute(
                "SELECT COUNT(*) FROM notes_meta WHERE id = ?", ("log-corrupt-later",)
            ).fetchone()[0]
            == 0
        )
        assert (
            conn.execute(
                "SELECT COUNT(*) FROM notes_fts WHERE id = ?", ("log-corrupt-later",)
            ).fetchone()[0]
            == 0
        )

        # Repeated sync while still broken does not double-count removal
        s3 = idx.sync()
        assert s3["removed"] == 0
        assert len(s3["skipped_errors"]) == 1

        # Fix the frontmatter -> note is indexed again
        _write_note(
            tmp_path,
            note_id="log-corrupt-later",
            note_type="log",
            title="Restored Valid Log",
            body="Unique restored_after_fix_token body.",
            updated_at="2026-12-03T10:00:00Z",
        )
        s4 = idx.sync()
        assert s4["indexed"] == 1
        assert "skipped_errors" not in s4
        assert [h["id"] for h in idx.search("restored_after_fix_token")] == ["log-corrupt-later"]
        assert (
            conn.execute(
                "SELECT COUNT(*) FROM notes_meta WHERE id = ?", ("log-corrupt-later",)
            ).fetchone()[0]
            == 1
        )
        assert (
            conn.execute(
                "SELECT COUNT(*) FROM notes_fts WHERE id = ?", ("log-corrupt-later",)
            ).fetchone()[0]
            == 1
        )


def test_sync_sanitizes_absolute_paths_from_oserror_messages(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bad_path = _write_note(
        tmp_path,
        note_id="log-unreadable",
        note_type="log",
        title="Unreadable Log",
        body="Body.",
    )

    def raise_perm_error(vault_root: Path, note_path: Path) -> None:
        raise PermissionError(13, "Permission denied", str(bad_path))

    monkeypatch.setattr("vault_memory_mcp.index.load_note_file", raise_perm_error)

    with VaultIndex(tmp_path) as idx:
        summary = idx.sync()
        assert len(summary["skipped_errors"]) == 1
        err_entry = summary["skipped_errors"][0]
        assert err_entry["path"] == "logs/log-unreadable.md"
        assert "logs/log-unreadable.md" in err_entry["error"]
        assert str(tmp_path) not in err_entry["error"]
        assert tmp_path.as_posix() not in err_entry["error"]
        assert repr(str(tmp_path))[1:-1] not in err_entry["error"]


def test_sync_indexes_subfolders_and_ignores_hidden_dirs(tmp_path: Path) -> None:
    sub_note = tmp_path / "decisions" / "2026" / "architecture" / "dec-sub.md"
    sub_note.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_text(
        sub_note,
        serialize_note(
            note_id="dec-sub",
            note_type="decision",
            title="Nested Architecture Decision",
            status="active",
            tags=["arch"],
            aliases=[],
            updated_at="2026-12-10T10:00:00Z",
            body="Unique subfolder_arch_token inside nested folder.",
        ),
    )
    hidden_note = tmp_path / "decisions" / ".hidden" / "dec-hidden.md"
    hidden_note.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_text(
        hidden_note,
        serialize_note(
            note_id="dec-hidden",
            note_type="decision",
            title="Hidden Folder Decision",
            status="active",
            tags=[],
            aliases=[],
            updated_at="2026-12-10T10:00:00Z",
            body="Unique hidden_dir_token must not be indexed.",
        ),
    )

    with VaultIndex(tmp_path) as idx:
        s1 = idx.sync()
        assert s1 == {"indexed": 1, "skipped": 0, "removed": 0, "total": 1}
        assert [h["id"] for h in idx.search("subfolder_arch_token")] == ["dec-sub"]
        assert idx.get_note_meta("dec-sub")["path"] == "decisions/2026/architecture/dec-sub.md"
        assert idx.search("hidden_dir_token", status="all") == []

        # Clean subsequent sync skips without touching index
        s2 = idx.sync()
        assert s2 == {"indexed": 0, "skipped": 1, "removed": 0, "total": 1}


def test_sync_reports_duplicate_ids_across_subfolders(tmp_path: Path) -> None:
    p1 = tmp_path / "decisions" / "alpha" / "first.md"
    p2 = tmp_path / "decisions" / "beta" / "second.md"
    for path, title in ((p1, "First Copy"), (p2, "Second Copy")):
        path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_text(
            path,
            serialize_note(
                note_id="dec-dup-sub",
                note_type="decision",
                title=title,
                status="active",
                tags=[],
                aliases=[],
                updated_at="2026-12-11T10:00:00Z",
                body=f"Body for {title}.",
            ),
        )

    with VaultIndex(tmp_path) as idx:
        summary = idx.sync()
        assert "skipped_errors" in summary
        assert len(summary["skipped_errors"]) == 1
        err = summary["skipped_errors"][0]
        assert err["path"] == "decisions/beta/second.md"
        assert "decisions/alpha/first.md" in err["error"]
        assert str(tmp_path) not in err["error"]
        assert idx.last_sync_duplicate_ids == {
            "dec-dup-sub": ["decisions/alpha/first.md", "decisions/beta/second.md"]
        }
