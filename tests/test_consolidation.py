"""Unit tests for vault_memory_mcp.consolidation and vault_memory_mcp.cli."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from vault_memory_mcp import cli
from vault_memory_mcp.consolidation import MemoryStore
from vault_memory_mcp.errors import (
    ERR_CONFLICT,
    ERR_INVALID_INPUT,
    ERR_NOT_FOUND,
    ERR_POTENTIAL_DUPLICATE,
    VaultMemoryError,
)


def test_upsert_create_read_update_and_conflict(tmp_path: Path) -> None:
    with MemoryStore(tmp_path) as store:
        created = store.upsert(
            note_id="dec-pgbouncer",
            title="Use PgBouncer Transaction Pooling",
            note_type="decision",
            content="Set pool_mode = transaction for Helios API.",
            tags=["postgres", "pooling"],
            aliases=["pgbouncer-tx-pool"],
            links=["proj-helios"],
        )
        assert created["action"] == "created"
        assert created["path"] == "decisions/dec-pgbouncer.md"
        assert (tmp_path / "decisions" / "dec-pgbouncer.md").is_file()

        # Immediately searchable
        found = store.search("pgbouncer-tx-pool")
        assert found["total_indexed"] == 1
        assert found["results"][0]["id"] == "dec-pgbouncer"

        # Read with truncation & links
        read_full = store.read("dec-pgbouncer")
        assert read_full["sha256"] == created["sha256"]
        assert read_full["truncated"] is False
        assert read_full["outgoing_links"] == ["proj-helios"]

        read_short = store.read("dec-pgbouncer", include_links=False, max_chars=20)
        assert read_short["truncated"] is True
        assert len(read_short["content"]) == 20
        assert read_short["outgoing_links"] == []
        assert read_short["backlinks"] == []

        # CAS mismatch raises ERR_CONFLICT
        with pytest.raises(VaultMemoryError) as exc_info:
            store.upsert(
                note_id="dec-pgbouncer",
                title="Use PgBouncer Transaction Pooling",
                note_type="decision",
                content="Stale write.",
                expected_sha256="deadbeef",
            )
        assert exc_info.value.code == ERR_CONFLICT
        assert exc_info.value.details["expected_sha256"] == "deadbeef"
        assert exc_info.value.details["current_sha256"] == created["sha256"]

        # CAS match succeeds
        updated = store.upsert(
            note_id="dec-pgbouncer",
            title="Use PgBouncer Transaction Pooling",
            note_type="decision",
            content="Updated pool_mode = transaction with max_client_conn = 500.",
            tags=["postgres", "pooling"],
            expected_sha256=created["sha256"],
        )
        assert updated["action"] == "updated"
        assert updated["sha256"] != created["sha256"]

        # Non-existent note with expected_sha256 raises ERR_CONFLICT
        with pytest.raises(VaultMemoryError) as exc_missing_cas:
            store.upsert(
                note_id="dec-missing",
                title="Missing",
                note_type="decision",
                content="Body",
                expected_sha256="abc",
            )
        assert exc_missing_cas.value.code == ERR_CONFLICT
        assert exc_missing_cas.value.details["current_sha256"] is None

        # Cannot change note_type of existing note
        with pytest.raises(VaultMemoryError) as exc_type_change:
            store.upsert(
                note_id="dec-pgbouncer",
                title="Changed type",
                note_type="log",
                content="Body",
            )
        assert exc_type_change.value.code == ERR_INVALID_INPUT


def test_duplicate_detection_and_force_new(tmp_path: Path) -> None:
    with MemoryStore(tmp_path) as store:
        store.upsert(
            note_id="dec-wal-sync",
            title="Enable WAL_SYNC_MODE fsync for durable commits",
            note_type="decision",
            content="Durability requires WAL_SYNC_MODE=fsync.",
            tags=["storage", "wal"],
            aliases=["wal durability"],
        )

        # Near-duplicate rejected before touching disk
        with pytest.raises(VaultMemoryError) as exc_dup:
            store.upsert(
                note_id="dec-wal-sync-2",
                title="Enable WAL_SYNC_MODE fsync for durability",
                note_type="decision",
                content="Another note.",
                tags=["storage", "wal"],
            )
        assert exc_dup.value.code == ERR_POTENTIAL_DUPLICATE
        candidates = exc_dup.value.details["candidates"]
        assert len(candidates) >= 1
        assert candidates[0]["id"] == "dec-wal-sync"
        assert {"id", "title", "score", "snippet"}.issubset(candidates[0].keys())
        assert not (tmp_path / "decisions" / "dec-wal-sync-2.md").exists()

        # force_new=True bypasses guard
        forced = store.upsert(
            note_id="dec-wal-sync-2",
            title="Enable WAL_SYNC_MODE fsync for durability",
            note_type="decision",
            content="Intentionally separate note.",
            tags=["storage", "wal"],
            force_new=True,
        )
        assert forced["action"] == "created"

        # Unrelated note sharing only one broad tag is allowed without force_new
        unrelated = store.upsert(
            note_id="dec-tls-certs",
            title="Rotate mTLS certificates every 24 hours",
            note_type="decision",
            content="Use SPIFFE workload identities.",
            tags=["storage"],
        )
        assert unrelated["action"] == "created"


def test_archive_preserves_file_and_unblocks_replacement(tmp_path: Path) -> None:
    with MemoryStore(tmp_path) as store:
        created = store.upsert(
            note_id="dec-old-cache",
            title="Use Memcached for session cache",
            note_type="decision",
            content="Memcached cluster on port 11211.",
            tags=["cache", "sessions"],
        )

        with pytest.raises(VaultMemoryError) as exc_nf:
            store.archive("dec-nonexistent", "unused")
        assert exc_nf.value.code == ERR_NOT_FOUND

        with pytest.raises(VaultMemoryError) as exc_cas:
            store.archive("dec-old-cache", "bad sha", expected_sha256="wrong")
        assert exc_cas.value.code == ERR_CONFLICT

        archived = store.archive(
            "dec-old-cache",
            "Superseded by Redis cluster decision",
            expected_sha256=created["sha256"],
        )
        assert archived["status"] == "archived"

        file_path = tmp_path / "decisions" / "dec-old-cache.md"
        assert file_path.is_file()
        assert "archive_reason: Superseded by Redis cluster decision" in file_path.read_text(
            encoding="utf-8"
        )

        # Excluded from default active search, visible in archived/all
        assert store.search("Memcached session cache")["results"] == []
        assert len(store.search("Memcached", status="archived")["results"]) == 1
        assert len(store.search("Memcached", status="all")["results"]) == 1

        # Archived note does not block creating a new replacement note
        replacement = store.upsert(
            note_id="dec-new-cache",
            title="Use Redis for session cache",
            note_type="decision",
            content="Replaced Memcached with Redis.",
            tags=["cache", "sessions"],
        )
        assert replacement["action"] == "created"

        stats = store.stats()
        assert stats["active_count"] == 1
        assert stats["archived_count"] == 1
        assert stats["by_type"]["decision"] == 2
        assert stats["db_size_bytes"] > 0
        assert stats["last_sync_at"] is not None


def test_read_missing_raises_not_found(tmp_path: Path) -> None:
    with MemoryStore(tmp_path) as store:
        with pytest.raises(VaultMemoryError) as exc_info:
            store.read("proj-does-not-exist")
        assert exc_info.value.code == ERR_NOT_FOUND


def test_cli_roundtrip(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert (
        cli.main(
            [
                "--vault",
                str(tmp_path),
                "upsert",
                "--id",
                "pref-style",
                "--title",
                "Prefer strict type hints",
                "--type",
                "preference",
                "--content",
                "Always annotate public functions.",
                "--tag",
                "python",
            ]
        )
        == 0
    )
    out = json.loads(capsys.readouterr().out)
    assert out["action"] == "created"

    assert cli.main(["--vault", str(tmp_path), "search", "strict type hints"]) == 0
    search_out = json.loads(capsys.readouterr().out)
    assert search_out["results"][0]["id"] == "pref-style"

    assert cli.main(["--vault", str(tmp_path), "read", "pref-style"]) == 0
    read_out = json.loads(capsys.readouterr().out)
    assert read_out["id"] == "pref-style"

    assert cli.main(["--vault", str(tmp_path), "stats"]) == 0
    stats_out = json.loads(capsys.readouterr().out)
    assert stats_out["active_count"] == 1

    assert cli.main(["--vault", str(tmp_path), "read", "missing-id"]) == 1
    err_out = json.loads(capsys.readouterr().err)
    assert err_out["error"]["code"] == ERR_NOT_FOUND
