"""Tests for the vault-memory-mcp MCPServer tools and protocol integration."""

from __future__ import annotations

import asyncio
import json
import tempfile
from pathlib import Path
from typing import Any

import anyio
import pytest
from mcp import ClientSession
from mcp.shared.memory import create_client_server_memory_streams

from vault_memory_mcp import cli, mcp_server
from vault_memory_mcp.errors import (
    ERR_CONFLICT,
    ERR_INVALID_INPUT,
    ERR_INVALID_PATH,
    ERR_NOT_FOUND,
    ERR_POTENTIAL_DUPLICATE,
)
from vault_memory_mcp.mcp_server import create_mcp_server, run_stdio_server


def _extract_payload(result: Any) -> dict[str, Any]:
    """Extract structured JSON dict from an MCP CallToolResult."""
    assert not result.is_error
    if getattr(result, "structured_content", None) is not None:
        return dict(result.structured_content)
    assert result.content, "Expected text or structured content from MCP tool call."
    return json.loads(result.content[0].text)


def test_tool_registration_and_schemas(tmp_path: Path) -> None:
    server = create_mcp_server(tmp_path)
    assert server.name == "vault-memory-mcp"

    tools = asyncio.run(server.list_tools())
    by_name = {tool.name: tool for tool in tools}
    assert set(by_name.keys()) == {
        "memory_search",
        "memory_list",
        "memory_read",
        "memory_upsert",
        "memory_archive",
        "memory_stats",
    }

    assert set(by_name["memory_list"].input_schema["properties"].keys()) == {
        "note_type",
        "tags",
        "status",
        "limit",
        "snippet_chars",
    }
    assert by_name["memory_list"].input_schema.get("required", []) == []

    assert set(by_name["memory_search"].input_schema["properties"].keys()) == {
        "query",
        "note_type",
        "tags",
        "status",
        "limit",
        "snippet_chars",
    }
    assert by_name["memory_search"].input_schema["required"] == ["query"]

    assert set(by_name["memory_read"].input_schema["properties"].keys()) == {
        "note_id",
        "include_links",
        "max_chars",
    }
    assert by_name["memory_read"].input_schema["required"] == ["note_id"]

    assert set(by_name["memory_upsert"].input_schema["properties"].keys()) == {
        "note_id",
        "title",
        "note_type",
        "content",
        "tags",
        "aliases",
        "links",
        "expected_sha256",
        "force_new",
        "reactivate",
    }
    assert set(by_name["memory_upsert"].input_schema["required"]) == {
        "note_id",
        "title",
        "note_type",
        "content",
    }

    assert set(by_name["memory_archive"].input_schema["properties"].keys()) == {
        "note_id",
        "reason",
        "expected_sha256",
    }
    assert set(by_name["memory_archive"].input_schema["required"]) == {
        "note_id",
        "reason",
    }

    assert by_name["memory_stats"].input_schema["properties"] == {}


def test_mcp_tools_end_to_end_lifecycle(tmp_path: Path) -> None:
    server = create_mcp_server(tmp_path)

    async def scenario() -> None:
        # Target note referenced by wikilinks for backlink verification
        target_res = _extract_payload(
            await server.call_tool(
                "memory_upsert",
                {
                    "note_id": "proj-helios",
                    "title": "Helios API Service",
                    "note_type": "project",
                    "content": "Core backend service for Helios telemetry.",
                    "tags": ["backend", "helios"],
                },
            )
        )
        assert target_res["action"] == "created"
        assert target_res["path"] == "projects/proj-helios.md"

        # Create a longer decision note linking to proj-helios
        long_body = (
            "Use PgBouncer in transaction pooling mode to prevent connection exhaustion. " * 4
        ).strip()
        created = _extract_payload(
            await server.call_tool(
                "memory_upsert",
                {
                    "note_id": "dec-pgbouncer",
                    "title": "Use PgBouncer Transaction Pooling",
                    "note_type": "decision",
                    "content": long_body,
                    "tags": ["postgres", "pooling"],
                    "aliases": ["pgbouncer-tx-pool"],
                    "links": ["proj-helios"],
                },
            )
        )
        assert created["action"] == "created"
        assert created["id"] == "dec-pgbouncer"
        assert created["path"] == "decisions/dec-pgbouncer.md"

        # Search by alias & tag filter
        search_res = _extract_payload(
            await server.call_tool(
                "memory_search",
                {
                    "query": "pgbouncer-tx-pool",
                    "note_type": "decision",
                    "tags": ["postgres"],
                    "limit": 5,
                    "snippet_chars": 80,
                },
            )
        )
        assert search_res["total_indexed"] == 2
        assert len(search_res["results"]) == 1
        assert search_res["results"][0]["id"] == "dec-pgbouncer"
        assert len(search_res["results"][0]["snippet"]) <= 80

        # List recent notes with optional filters
        list_res = _extract_payload(
            await server.call_tool(
                "memory_list",
                {"limit": 5, "snippet_chars": 80},
            )
        )
        assert list_res["total_indexed"] == 2
        assert {item["id"] for item in list_res["results"]} == {"proj-helios", "dec-pgbouncer"}
        assert all(len(item["snippet"]) <= 80 for item in list_res["results"])

        list_filtered = _extract_payload(
            await server.call_tool(
                "memory_list",
                {"note_type": "decision", "tags": ["postgres"]},
            )
        )
        assert [item["id"] for item in list_filtered["results"]] == ["dec-pgbouncer"]

        # Read full with links and backlinks
        read_decision = _extract_payload(
            await server.call_tool("memory_read", {"note_id": "dec-pgbouncer"})
        )
        assert read_decision["truncated"] is False
        assert read_decision["sha256"] == created["sha256"]
        assert read_decision["outgoing_links"] == ["proj-helios"]

        read_project = _extract_payload(
            await server.call_tool("memory_read", {"note_id": "proj-helios"})
        )
        assert read_project["backlinks"] == ["dec-pgbouncer"]

        # Read with truncation and include_links=False
        read_truncated = _extract_payload(
            await server.call_tool(
                "memory_read",
                {"note_id": "dec-pgbouncer", "include_links": False, "max_chars": 30},
            )
        )
        assert read_truncated["truncated"] is True
        assert len(read_truncated["content"]) == 30
        assert read_truncated["outgoing_links"] == []
        assert read_truncated["backlinks"] == []

        # Duplicate guard returns structured ERR_POTENTIAL_DUPLICATE
        dup_err = _extract_payload(
            await server.call_tool(
                "memory_upsert",
                {
                    "note_id": "dec-pgbouncer-dup",
                    "title": "Use PgBouncer Transaction Pooling",
                    "note_type": "decision",
                    "content": "Duplicate candidate.",
                    "tags": ["postgres", "pooling"],
                },
            )
        )
        assert dup_err["error"]["code"] == ERR_POTENTIAL_DUPLICATE
        assert dup_err["error"]["details"]["candidates"][0]["id"] == "dec-pgbouncer"

        # Stale CAS sha256 returns structured ERR_CONFLICT
        conflict_err = _extract_payload(
            await server.call_tool(
                "memory_upsert",
                {
                    "note_id": "dec-pgbouncer",
                    "title": "Use PgBouncer Transaction Pooling",
                    "note_type": "decision",
                    "content": "Stale update attempt.",
                    "expected_sha256": "0" * 64,
                },
            )
        )
        assert conflict_err["error"]["code"] == ERR_CONFLICT
        assert conflict_err["error"]["details"]["current_sha256"] == created["sha256"]

        # Valid CAS update succeeds
        updated = _extract_payload(
            await server.call_tool(
                "memory_upsert",
                {
                    "note_id": "dec-pgbouncer",
                    "title": "Use PgBouncer Transaction Pooling",
                    "note_type": "decision",
                    "content": "Updated max_client_conn = 500.",
                    "tags": ["postgres", "pooling"],
                    "expected_sha256": created["sha256"],
                },
            )
        )
        assert updated["action"] == "updated"
        assert updated["sha256"] != created["sha256"]

        # Archive note with matching sha256
        archived = _extract_payload(
            await server.call_tool(
                "memory_archive",
                {
                    "note_id": "dec-pgbouncer",
                    "reason": "Migrated to RDS Proxy",
                    "expected_sha256": updated["sha256"],
                },
            )
        )
        assert archived["id"] == "dec-pgbouncer"
        assert archived["status"] == "archived"

        # Archived note excluded from active search, visible in archived search
        active_search = _extract_payload(
            await server.call_tool("memory_search", {"query": "PgBouncer"})
        )
        assert active_search["results"] == []

        archived_search = _extract_payload(
            await server.call_tool(
                "memory_search", {"query": "PgBouncer", "status": "archived"}
            )
        )
        assert [hit["id"] for hit in archived_search["results"]] == ["dec-pgbouncer"]

        # Stats reflect 1 active + 1 archived
        stats = _extract_payload(await server.call_tool("memory_stats", {}))
        assert stats["active_count"] == 1
        assert stats["archived_count"] == 1
        assert stats["by_type"]["project"] == 1
        assert stats["by_type"]["decision"] == 1
        assert stats["db_size_bytes"] > 0
        assert stats["last_sync_at"] is not None

    asyncio.run(scenario())


def test_structured_errors_and_no_host_path_leaks(tmp_path: Path) -> None:
    vault_dir = tmp_path / "vault"
    vault_dir.mkdir()
    # Malformed note to verify host vault path is scrubbed from error messages/details
    bad_note = vault_dir / "logs" / "log-bad.md"
    bad_note.parent.mkdir(parents=True)
    bad_note.write_text("missing frontmatter", encoding="utf-8")

    server = create_mcp_server(vault_dir)

    async def scenario() -> None:
        invalid_read = _extract_payload(
            await server.call_tool("memory_read", {"note_id": "../secret"})
        )
        assert invalid_read["error"]["code"] == ERR_INVALID_PATH
        assert str(vault_dir) not in json.dumps(invalid_read)

        invalid_upsert = _extract_payload(
            await server.call_tool(
                "memory_upsert",
                {
                    "note_id": "sub/escape",
                    "title": "Bad",
                    "note_type": "log",
                    "content": "Nope",
                },
            )
        )
        assert invalid_upsert["error"]["code"] == ERR_INVALID_PATH
        assert str(vault_dir) not in json.dumps(invalid_upsert)

        missing_read = _extract_payload(
            await server.call_tool("memory_read", {"note_id": "proj-missing"})
        )
        assert missing_read["error"]["code"] == ERR_NOT_FOUND

        malformed_read = _extract_payload(
            await server.call_tool("memory_read", {"note_id": "log-bad"})
        )
        assert malformed_read["error"]["code"] == ERR_INVALID_INPUT
        serialized = json.dumps(malformed_read)
        assert str(vault_dir) not in serialized
        assert vault_dir.as_posix() not in serialized
        assert "Traceback" not in serialized

    asyncio.run(scenario())


def test_mcp_protocol_in_memory_session_roundtrip(tmp_path: Path) -> None:
    server = create_mcp_server(tmp_path)

    async def scenario() -> None:
        async with create_client_server_memory_streams() as (client_streams, server_streams):
            client_read, client_write = client_streams
            server_read, server_write = server_streams

            async with anyio.create_task_group() as tg:
                tg.start_soon(
                    server._lowlevel_server.run,
                    server_read,
                    server_write,
                    server._lowlevel_server.create_initialization_options(),
                )
                async with ClientSession(client_read, client_write) as session:
                    init_res = await session.initialize()
                    assert init_res.server_info.name == "vault-memory-mcp"

                    tools_res = await session.list_tools()
                    assert {t.name for t in tools_res.tools} == {
                        "memory_search",
                        "memory_list",
                        "memory_read",
                        "memory_upsert",
                        "memory_archive",
                        "memory_stats",
                    }

                    upsert_res = await session.call_tool(
                        "memory_upsert",
                        {
                            "note_id": "pref-mypy",
                            "title": "Enable strict type checking",
                            "note_type": "preference",
                            "content": "Run mypy --strict in CI.",
                            "tags": ["python", "typing"],
                        },
                    )
                    upsert_data = _extract_payload(upsert_res)
                    assert upsert_data["action"] == "created"

                    search_res = await session.call_tool(
                        "memory_search",
                        {"query": "strict type checking"},
                    )
                    search_data = _extract_payload(search_res)
                    assert search_data["results"][0]["id"] == "pref-mypy"

                    read_res = await session.call_tool(
                        "memory_read",
                        {"note_id": "pref-mypy"},
                    )
                    read_data = _extract_payload(read_res)
                    assert read_data["id"] == "pref-mypy"
                    assert read_data["sha256"] == upsert_data["sha256"]

                    stats_res = await session.call_tool("memory_stats", {})
                    stats_data = _extract_payload(stats_res)
                    assert stats_data["active_count"] == 1

                tg.cancel_scope.cancel()

    anyio.run(scenario)


def test_windows_tempdir_cleanup_and_stdio_wiring(monkeypatch: pytest.MonkeyPatch) -> None:
    # Verify all DB handles are closed after tool calls so TemporaryDirectory cleans up on Windows.
    with tempfile.TemporaryDirectory() as raw_dir:
        vault_dir = Path(raw_dir)
        server = create_mcp_server(vault_dir)

        async def run_calls() -> None:
            res = _extract_payload(
                await server.call_tool(
                    "memory_upsert",
                    {
                        "note_id": "log-cleanup",
                        "title": "Windows cleanup check",
                        "note_type": "log",
                        "content": "Verify SQLite handle closes after call.",
                    },
                )
            )
            assert res["action"] == "created"
            stats = _extract_payload(await server.call_tool("memory_stats", {}))
            assert stats["active_count"] == 1

        asyncio.run(run_calls())

    assert not vault_dir.exists()

    called: dict[str, Any] = {}

    def fake_run(self: Any, transport: str = "stdio", **kwargs: Any) -> None:
        called["name"] = self.name
        called["transport"] = transport

    monkeypatch.setattr("mcp.server.mcpserver.MCPServer.run", fake_run)
    with tempfile.TemporaryDirectory() as raw_dir:
        run_stdio_server(vault_root=raw_dir)
        assert called == {"name": "vault-memory-mcp", "transport": "stdio"}

        called.clear()
        assert cli.main(["--vault", raw_dir, "mcp-serve"]) == 0
        assert called == {"name": "vault-memory-mcp", "transport": "stdio"}
        assert mcp_server.__name__ == "vault_memory_mcp.mcp_server"


def test_cli_accepts_vault_before_and_after_subcommand(tmp_path: Path) -> None:
    parser = cli.build_parser()
    for argv in (
        ["--vault", str(tmp_path), "mcp-serve"],
        ["mcp-serve", "--vault", str(tmp_path)],
        ["--vault", str(tmp_path), "reindex"],
        ["reindex", "--vault", str(tmp_path)],
        ["--vault", str(tmp_path), "list", "--limit", "3"],
        ["list", "--vault", str(tmp_path), "--type", "log"],
    ):
        args = parser.parse_args(argv)
        vault_root, db_path = cli._resolve_paths(args)
        assert vault_root == tmp_path.resolve()
        assert db_path is None


def test_mcp_search_list_stats_include_relative_skipped_errors(tmp_path: Path) -> None:
    vault_dir = tmp_path / "vault"
    vault_dir.mkdir()
    server = create_mcp_server(vault_dir)

    async def scenario() -> None:
        await server.call_tool(
            "memory_upsert",
            {
                "note_id": "log-ok",
                "title": "Healthy MCP Note",
                "note_type": "log",
                "content": "Valid searchable MCP content.",
            },
        )

        clean_stats = _extract_payload(await server.call_tool("memory_stats", {}))
        assert clean_stats["skipped_errors"] == []

        bad_note = vault_dir / "logs" / "bad-status.md"
        bad_note.write_text(
            "---\n"
            "id: log-bad-status\n"
            "type: log\n"
            "title: Bad Status Note\n"
            "status: archivd\n"
            "tags: []\n"
            "aliases: []\n"
            "updated_at: '2026-12-01T10:00:00Z'\n"
            "---\n\n"
            "Broken frontmatter.\n",
            encoding="utf-8",
        )

        for tool_name, tool_args in (
            ("memory_search", {"query": "searchable MCP"}),
            ("memory_list", {}),
            ("memory_stats", {}),
        ):
            payload = _extract_payload(await server.call_tool(tool_name, tool_args))
            assert "skipped_errors" in payload
            assert len(payload["skipped_errors"]) == 1
            err_entry = payload["skipped_errors"][0]
            assert err_entry["path"] == "logs/bad-status.md"
            assert "logs/bad-status.md" in err_entry["error"]
            serialized = json.dumps(payload)
            assert str(vault_dir) not in serialized
            assert vault_dir.as_posix() not in serialized
            assert repr(str(vault_dir))[1:-1] not in serialized

    asyncio.run(scenario())
