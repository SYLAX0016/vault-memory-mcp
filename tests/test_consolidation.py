"""Unit tests for vault_memory_mcp.consolidation and vault_memory_mcp.cli."""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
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


def test_concurrent_cas_updates_prevent_lost_writes(tmp_path: Path) -> None:
    with MemoryStore(tmp_path) as store:
        created = store.upsert(
            note_id="dec-race",
            title="Concurrency test",
            note_type="decision",
            content="v0",
            tags=["concurrency"],
        )
        current_sha = created["sha256"]

    def attempt_update(worker_id: int, expected_sha: str) -> str:
        with MemoryStore(tmp_path) as worker_store:
            try:
                res = worker_store.upsert(
                    note_id="dec-race",
                    title="Concurrency test",
                    note_type="decision",
                    content=f"update-by-{worker_id}",
                    expected_sha256=expected_sha,
                )
                return f"ok:{res['sha256']}"
            except VaultMemoryError as exc:
                assert exc.code == ERR_CONFLICT
                return "conflict"

    for round_idx in range(10):
        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(attempt_update, round_idx * 2, current_sha)
            f2 = pool.submit(attempt_update, round_idx * 2 + 1, current_sha)
            outcomes = [f1.result(), f2.result()]

        oks = [o for o in outcomes if o.startswith("ok:")]
        conflicts = [o for o in outcomes if o == "conflict"]
        assert len(oks) == 1, f"Round {round_idx}: expected 1 ok, got {outcomes}"
        assert len(conflicts) == 1, f"Round {round_idx}: expected 1 conflict, got {outcomes}"
        current_sha = oks[0].split(":", 1)[1]


def test_upsert_and_archive_preserve_tags_aliases_and_custom_frontmatter(tmp_path: Path) -> None:
    note_path = tmp_path / "decisions" / "dec-custom-fm.md"
    note_path.parent.mkdir(parents=True, exist_ok=True)
    note_path.write_text(
        "---\n"
        "id: dec-custom-fm\n"
        "type: decision\n"
        "title: Custom Frontmatter\n"
        "status: active\n"
        "tags:\n"
        "- alpha\n"
        "- beta\n"
        "aliases:\n"
        "- custom-alias\n"
        "updated_at: '2026-12-01T10:00:00Z'\n"
        "cssclasses:\n"
        "- wide-note\n"
        "author: giselle\n"
        "---\n\n"
        "Original body.\n",
        encoding="utf-8",
    )

    with MemoryStore(tmp_path) as store:
        # Passing tags=None and aliases=None preserves existing values and custom frontmatter
        updated = store.upsert(
            note_id="dec-custom-fm",
            title="Custom Frontmatter",
            note_type="decision",
            content="Updated body.",
        )
        assert updated["action"] == "updated"
        read_back = store.read("dec-custom-fm")
        assert read_back["metadata"]["tags"] == ["alpha", "beta"]
        assert read_back["metadata"]["aliases"] == ["custom-alias"]
        raw = note_path.read_text(encoding="utf-8")
        assert "author: giselle" in raw
        assert "wide-note" in raw

        # Passing empty lists explicitly clears tags/aliases while keeping custom frontmatter
        cleared = store.upsert(
            note_id="dec-custom-fm",
            title="Custom Frontmatter",
            note_type="decision",
            content="Cleared metadata body.",
            tags=[],
            aliases=[],
            expected_sha256=updated["sha256"],
        )
        read_cleared = store.read("dec-custom-fm")
        assert read_cleared["metadata"]["tags"] == []
        assert read_cleared["metadata"]["aliases"] == []
        raw_cleared = note_path.read_text(encoding="utf-8")
        assert "author: giselle" in raw_cleared
        assert "wide-note" in raw_cleared

        # Archiving also preserves custom frontmatter
        store.archive("dec-custom-fm", "Done", expected_sha256=cleared["sha256"])
        raw_archived = note_path.read_text(encoding="utf-8")
        assert "author: giselle" in raw_archived
        assert "wide-note" in raw_archived


def test_read_update_archive_when_id_differs_from_filename(tmp_path: Path) -> None:
    custom_path = tmp_path / "decisions" / "human-readable-name.md"
    custom_path.parent.mkdir(parents=True, exist_ok=True)
    custom_path.write_text(
        "---\n"
        "id: dec-mismatched\n"
        "type: decision\n"
        "title: Mismatched Filename Note\n"
        "status: active\n"
        "tags: [obsidian]\n"
        "aliases: []\n"
        "updated_at: '2026-12-01T10:00:00Z'\n"
        "---\n\n"
        "Stored under a human-readable filename.\n",
        encoding="utf-8",
    )

    with MemoryStore(tmp_path) as store:
        found = store.search("human-readable filename")
        assert [hit["id"] for hit in found["results"]] == ["dec-mismatched"]

        read_res = store.read("dec-mismatched")
        assert read_res["id"] == "dec-mismatched"

        updated = store.upsert(
            note_id="dec-mismatched",
            title="Mismatched Filename Note",
            note_type="decision",
            content="Updated in place.",
            expected_sha256=read_res["sha256"],
        )
        assert updated["action"] == "updated"
        assert updated["path"] == "decisions/human-readable-name.md"
        assert not (tmp_path / "decisions" / "dec-mismatched.md").exists()

        archived = store.archive(
            "dec-mismatched",
            "Retired",
            expected_sha256=updated["sha256"],
        )
        assert archived["status"] == "archived"


def test_updating_archived_note_requires_reactivate(tmp_path: Path) -> None:
    with MemoryStore(tmp_path) as store:
        created = store.upsert(
            note_id="dec-arch-guard",
            title="Archived Guard Decision",
            note_type="decision",
            content="Initial content.",
            tags=["lifecycle"],
        )
        archived = store.archive(
            "dec-arch-guard",
            "Temporarily superseded",
            expected_sha256=created["sha256"],
        )

        # Updating without reactivate=True is rejected with ERR_CONFLICT
        with pytest.raises(VaultMemoryError) as exc_info:
            store.upsert(
                note_id="dec-arch-guard",
                title="Archived Guard Decision",
                note_type="decision",
                content="Should fail.",
                expected_sha256=archived["sha256"],
            )
        assert exc_info.value.code == ERR_CONFLICT

        # Updating with reactivate=True restores active status and search visibility
        reactivated = store.upsert(
            note_id="dec-arch-guard",
            title="Archived Guard Decision",
            note_type="decision",
            content="Reactivated content.",
            expected_sha256=archived["sha256"],
            reactivate=True,
        )
        assert reactivated["action"] == "updated"
        read_res = store.read("dec-arch-guard")
        assert read_res["metadata"]["status"] == "active"
        assert "archived_at" not in read_res["metadata"]
        assert "archive_reason" not in read_res["metadata"]
        assert read_res["metadata"]["tags"] == ["lifecycle"]
        assert [h["id"] for h in store.search("Reactivated content")["results"]] == [
            "dec-arch-guard"
        ]


def test_mismatched_filename_id_does_not_overwrite_or_cross_operate(tmp_path: Path) -> None:
    collision_path = tmp_path / "logs" / "file-name.md"
    collision_path.parent.mkdir(parents=True, exist_ok=True)
    original_content = (
        "---\n"
        "id: other-id\n"
        "type: log\n"
        "title: Original Other Note\n"
        "status: active\n"
        "tags: [keep]\n"
        "aliases: []\n"
        "updated_at: '2026-12-01T10:00:00Z'\n"
        "---\n\n"
        "Must never be overwritten or archived via file-name.\n"
    )
    collision_path.write_text(original_content, encoding="utf-8")

    with MemoryStore(tmp_path) as store:
        assert store._resolve_existing_note_path("file-name") is None

        with pytest.raises(VaultMemoryError) as exc_read:
            store.read("file-name")
        assert exc_read.value.code == ERR_NOT_FOUND

        with pytest.raises(VaultMemoryError) as exc_archive:
            store.archive("file-name", "Should not affect other-id")
        assert exc_archive.value.code == ERR_NOT_FOUND
        assert collision_path.read_text(encoding="utf-8") == original_content

        # Creating with the colliding filename must return ERR_CONFLICT even with force_new=True
        for force_new in (False, True):
            with pytest.raises(VaultMemoryError) as exc_upsert:
                store.upsert(
                    note_id="file-name",
                    title="Completely Different Title",
                    note_type="log",
                    content="Attempted overwrite.",
                    force_new=force_new,
                )
            assert exc_upsert.value.code == ERR_CONFLICT
            assert str(tmp_path) not in exc_upsert.value.message
            assert tmp_path.as_posix() not in exc_upsert.value.message
            assert collision_path.read_text(encoding="utf-8") == original_content

        # When another file holds id: file-name, resolution falls back to the index
        real_path = tmp_path / "logs" / "real-file-name.md"
        real_path.write_text(
            "---\n"
            "id: file-name\n"
            "type: log\n"
            "title: Actual File Name Note\n"
            "status: active\n"
            "tags: [target]\n"
            "aliases: []\n"
            "updated_at: '2026-12-02T10:00:00Z'\n"
            "---\n\n"
            "Real body for file-name.\n",
            encoding="utf-8",
        )
        assert store._resolve_existing_note_path("file-name") == real_path.resolve()

        read_real = store.read("file-name")
        assert read_real["id"] == "file-name"
        assert "Real body" in read_real["content"]

        updated = store.upsert(
            note_id="file-name",
            title="Actual File Name Note",
            note_type="log",
            content="Updated real body.",
            expected_sha256=read_real["sha256"],
        )
        assert updated["action"] == "updated"
        assert updated["path"] == "logs/real-file-name.md"
        assert collision_path.read_text(encoding="utf-8") == original_content

        archived = store.archive(
            "file-name",
            "Retired target",
            expected_sha256=updated["sha256"],
        )
        assert archived["id"] == "file-name"
        assert archived["status"] == "archived"
        assert collision_path.read_text(encoding="utf-8") == original_content


def test_cli_search_list_stats_report_skipped_errors_with_relative_paths(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    with MemoryStore(tmp_path) as store:
        store.upsert(
            note_id="log-healthy",
            title="Healthy Entry",
            note_type="log",
            content="Searchable healthy content.",
            force_new=True,
        )

    assert cli.main(["--vault", str(tmp_path), "search", "healthy"]) == 0
    clean_search = json.loads(capsys.readouterr().out)
    assert clean_search["skipped_errors"] == []

    bad_path = tmp_path / "logs" / "bad-status.md"
    bad_path.write_text(
        "---\n"
        "id: log-bad-status\n"
        "type: log\n"
        "title: Bad Status Note\n"
        "status: archivd\n"
        "tags: []\n"
        "aliases: []\n"
        "updated_at: '2026-12-01T10:00:00Z'\n"
        "---\n\n"
        "Invalid status typo.\n",
        encoding="utf-8",
    )

    for argv in (
        ["--vault", str(tmp_path), "search", "healthy"],
        ["--vault", str(tmp_path), "list"],
        ["--vault", str(tmp_path), "stats"],
    ):
        assert cli.main(argv) == 0
        raw_out = capsys.readouterr().out
        payload = json.loads(raw_out)
        assert "skipped_errors" in payload
        assert len(payload["skipped_errors"]) == 1
        err_entry = payload["skipped_errors"][0]
        assert err_entry["path"] == "logs/bad-status.md"
        assert "logs/bad-status.md" in err_entry["error"]
        assert str(tmp_path) not in raw_out
        assert tmp_path.as_posix() not in raw_out
        assert repr(str(tmp_path))[1:-1] not in raw_out


def test_subfolder_read_upsert_archive_preserves_path_and_new_notes_stay_at_root(
    tmp_path: Path,
) -> None:
    sub_note = tmp_path / "projects" / "platform" / "2026" / "custom-name.md"
    sub_note.parent.mkdir(parents=True, exist_ok=True)
    sub_note.write_text(
        "---\n"
        "id: proj-nested\n"
        "type: project\n"
        "title: Nested Platform Service\n"
        "status: active\n"
        "tags: [platform]\n"
        "aliases: [nested-svc]\n"
        "updated_at: '2026-12-10T10:00:00Z'\n"
        "---\n\n"
        "Initial nested body.\n",
        encoding="utf-8",
    )

    with MemoryStore(tmp_path) as store:
        # Read finds note in subfolder by id
        read_res = store.read("proj-nested")
        assert read_res["id"] == "proj-nested"
        assert "Initial nested body." in read_res["content"]

        # Upsert updates in place and keeps the exact subfolder path
        updated = store.upsert(
            note_id="proj-nested",
            title="Nested Platform Service",
            note_type="project",
            content="Updated nested body.",
            expected_sha256=read_res["sha256"],
        )
        assert updated["action"] == "updated"
        assert updated["path"] == "projects/platform/2026/custom-name.md"
        assert not (tmp_path / "projects" / "proj-nested.md").exists()

        # Brand new note is still created at the root of its typed folder
        created = store.upsert(
            note_id="proj-root-new",
            title="Root Level Service",
            note_type="project",
            content="Created at projects root.",
        )
        assert created["action"] == "created"
        assert created["path"] == "projects/proj-root-new.md"
        assert (tmp_path / "projects" / "proj-root-new.md").is_file()

        # Archive locates note in subfolder and preserves its file path
        archived = store.archive(
            "proj-nested",
            "Completed migration",
            expected_sha256=updated["sha256"],
        )
        assert archived["status"] == "archived"
        assert sub_note.is_file()
        assert "status: archived" in sub_note.read_text(encoding="utf-8")
        assert not (tmp_path / "projects" / "proj-nested.md").exists()


def test_cannot_create_existing_subfolder_id_even_with_force_new(tmp_path: Path) -> None:
    sub_active = tmp_path / "decisions" / "team-a" / "dec-existing-sub.md"
    sub_active.parent.mkdir(parents=True, exist_ok=True)
    sub_active.write_text(
        "---\n"
        "id: dec-existing-sub\n"
        "type: decision\n"
        "title: Existing Subfolder Decision\n"
        "status: active\n"
        "tags: [sub]\n"
        "aliases: []\n"
        "updated_at: '2026-12-10T10:00:00Z'\n"
        "---\n\n"
        "Lives in subfolder.\n",
        encoding="utf-8",
    )
    sub_archived = tmp_path / "decisions" / "archive" / "dec-arch-sub.md"
    sub_archived.parent.mkdir(parents=True, exist_ok=True)
    sub_archived.write_text(
        "---\n"
        "id: dec-arch-sub\n"
        "type: decision\n"
        "title: Archived Subfolder Decision\n"
        "status: archived\n"
        "tags: []\n"
        "aliases: []\n"
        "updated_at: '2026-12-09T10:00:00Z'\n"
        "archived_at: '2026-12-10T10:00:00Z'\n"
        "archive_reason: Superseded\n"
        "---\n\n"
        "Archived in subfolder.\n",
        encoding="utf-8",
    )

    with MemoryStore(tmp_path) as store:
        # Active subfolder id with force_new=True updates in place rather than creating at root
        res = store.upsert(
            note_id="dec-existing-sub",
            title="Existing Subfolder Decision",
            note_type="decision",
            content="Updated in subfolder.",
            force_new=True,
        )
        assert res["action"] == "updated"
        assert res["path"] == "decisions/team-a/dec-existing-sub.md"
        assert not (tmp_path / "decisions" / "dec-existing-sub.md").exists()

        # Different note_type with force_new=True must fail without creating at logs/ root
        with pytest.raises(VaultMemoryError) as exc_type:
            store.upsert(
                note_id="dec-existing-sub",
                title="Wrong Type Attempt",
                note_type="log",
                content="Should not create.",
                force_new=True,
            )
        assert exc_type.value.code == ERR_INVALID_INPUT
        assert not (tmp_path / "logs" / "dec-existing-sub.md").exists()

        # Archived subfolder id with force_new=True must fail without creating at root
        with pytest.raises(VaultMemoryError) as exc_arch:
            store.upsert(
                note_id="dec-arch-sub",
                title="Archived Collision Attempt",
                note_type="decision",
                content="Should not create.",
                force_new=True,
            )
        assert exc_arch.value.code == ERR_CONFLICT
        assert not (tmp_path / "decisions" / "dec-arch-sub.md").exists()


def test_duplicate_ids_reported_in_skipped_errors_and_block_writes_to_all(
    tmp_path: Path,
) -> None:
    root_copy = tmp_path / "decisions" / "dec-collision.md"
    sub_copy = tmp_path / "decisions" / "nested" / "dec-collision-copy.md"
    root_copy.parent.mkdir(parents=True, exist_ok=True)
    sub_copy.parent.mkdir(parents=True, exist_ok=True)

    root_text = (
        "---\n"
        "id: dec-collision\n"
        "type: decision\n"
        "title: Root Copy\n"
        "status: active\n"
        "tags: [dup]\n"
        "aliases: []\n"
        "updated_at: '2026-12-10T10:00:00Z'\n"
        "---\n\n"
        "Root body must stay untouched.\n"
    )
    sub_text = (
        "---\n"
        "id: dec-collision\n"
        "type: decision\n"
        "title: Subfolder Copy\n"
        "status: active\n"
        "tags: [dup]\n"
        "aliases: []\n"
        "updated_at: '2026-12-11T10:00:00Z'\n"
        "---\n\n"
        "Subfolder body must stay untouched.\n"
    )
    root_copy.write_text(root_text, encoding="utf-8")
    sub_copy.write_text(sub_text, encoding="utf-8")

    with MemoryStore(tmp_path) as store:
        for payload in (
            store.search("Copy"),
            store.list_recent(),
            store.stats(),
        ):
            assert len(payload["skipped_errors"]) == 1
            err = payload["skipped_errors"][0]
            assert err["path"] == "decisions/nested/dec-collision-copy.md"
            assert "decisions/dec-collision.md" in err["error"]
            assert str(tmp_path) not in err["error"]

        # upsert (with or without force_new) must fail and leave both files untouched
        for force_new in (False, True):
            with pytest.raises(VaultMemoryError) as exc_up:
                store.upsert(
                    note_id="dec-collision",
                    title="Overwrite Attempt",
                    note_type="decision",
                    content="Must not write.",
                    force_new=force_new,
                )
            assert exc_up.value.code == ERR_CONFLICT
            assert exc_up.value.details["paths"] == [
                "decisions/dec-collision.md",
                "decisions/nested/dec-collision-copy.md",
            ]
            assert root_copy.read_text(encoding="utf-8") == root_text
            assert sub_copy.read_text(encoding="utf-8") == sub_text

        # archive must also fail and leave both files untouched
        with pytest.raises(VaultMemoryError) as exc_arch:
            store.archive("dec-collision", "Should not archive ambiguous id")
        assert exc_arch.value.code == ERR_CONFLICT
        assert root_copy.read_text(encoding="utf-8") == root_text
        assert sub_copy.read_text(encoding="utf-8") == sub_text

        # Removing the duplicate unblocks updates on the remaining file
        root_copy.unlink()
        recovered = store.upsert(
            note_id="dec-collision",
            title="Subfolder Copy",
            note_type="decision",
            content="Updated safely after duplicate removal.",
        )
        assert recovered["action"] == "updated"
        assert recovered["path"] == "decisions/nested/dec-collision-copy.md"
        assert not root_copy.exists()
