"""MCP server exposing vault-memory-mcp tools over stdio and in-process transports."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from mcp.server.mcpserver import MCPServer

from vault_memory_mcp.consolidation import MemoryStore
from vault_memory_mcp.errors import VaultMemoryError


def _sanitize_text(text: str, forbidden_roots: tuple[str, ...]) -> str:
    """Replace host absolute root prefixes in error text with safe placeholders."""
    sanitized = text
    for root in forbidden_roots:
        if root and root in sanitized:
            sanitized = sanitized.replace(root, "<vault>")
    return sanitized


def _sanitize_value(value: Any, forbidden_roots: tuple[str, ...]) -> Any:
    """Recursively sanitize host path strings inside an error payload."""
    if isinstance(value, str):
        return _sanitize_text(value, forbidden_roots)
    if isinstance(value, Path):
        return _sanitize_text(str(value), forbidden_roots)
    if isinstance(value, dict):
        return {str(k): _sanitize_value(v, forbidden_roots) for k, v in value.items()}
    if isinstance(value, list):
        return [_sanitize_value(item, forbidden_roots) for item in value]
    return value


def _build_forbidden_roots(vault_root: Path, db_path: Path | None) -> tuple[str, ...]:
    """Build candidate native and POSIX string forms of host root paths to scrub."""
    candidates: list[str] = []
    for path_obj in (vault_root, db_path):
        if path_obj is None:
            continue
        for raw in (str(path_obj), path_obj.as_posix()):
            if raw and raw not in candidates:
                candidates.append(raw)
    return tuple(sorted(candidates, key=len, reverse=True))


def _execute_store_op(
    vault_root: Path,
    db_path: Path | None,
    forbidden_roots: tuple[str, ...],
    operation: Callable[[MemoryStore], dict[str, Any]],
) -> dict[str, Any]:
    """Run a MemoryStore operation, closing the DB connection and catching structured errors."""
    try:
        with MemoryStore(vault_root, db_path=db_path) as store:
            return operation(store)
    except VaultMemoryError as exc:
        return _sanitize_value(exc.to_dict(), forbidden_roots)
    except Exception:  # noqa: BLE001 - prevent stack traces or host paths from leaking over MCP
        return {
            "error": {
                "code": "ERR_INTERNAL",
                "message": "Internal memory store error.",
                "details": {},
            }
        }


def create_mcp_server(
    vault_root: Path | str,
    db_path: Path | str | None = None,
) -> MCPServer:
    """Create and configure the vault-memory-mcp MCPServer instance."""
    resolved_vault = Path(vault_root).expanduser().resolve()
    resolved_db = Path(db_path).expanduser().resolve() if db_path is not None else None
    forbidden_roots = _build_forbidden_roots(resolved_vault, resolved_db)

    server = MCPServer(
        name="vault-memory-mcp",
        instructions=(
            "Local-first Markdown persistent memory vault. "
            "Search with memory_search or browse recent notes with memory_list, "
            "read selectively with memory_read, "
            "and pass expected_sha256 when updating or archiving notes."
        ),
    )

    @server.tool()
    def memory_search(
        query: str,
        note_type: str | None = None,
        tags: list[str] | None = None,
        status: str = "active",
        limit: int = 5,
        snippet_chars: int = 240,
    ) -> dict[str, Any]:
        """Search indexed Markdown notes using FTS5 BM25 ranking with bounded snippets."""
        return _execute_store_op(
            resolved_vault,
            resolved_db,
            forbidden_roots,
            lambda store: store.search(
                query,
                note_type=note_type,
                tags=tags,
                status=status,
                limit=limit,
                snippet_chars=snippet_chars,
            ),
        )

    @server.tool()
    def memory_list(
        note_type: str | None = None,
        tags: list[str] | None = None,
        status: str = "active",
        limit: int = 10,
        snippet_chars: int = 240,
    ) -> dict[str, Any]:
        """List indexed Markdown notes ordered by updated_at descending with bounded snippets."""
        return _execute_store_op(
            resolved_vault,
            resolved_db,
            forbidden_roots,
            lambda store: store.list_recent(
                note_type=note_type,
                tags=tags,
                status=status,
                limit=limit,
                snippet_chars=snippet_chars,
            ),
        )

    @server.tool()
    def memory_read(
        note_id: str,
        include_links: bool = True,
        max_chars: int = 4000,
    ) -> dict[str, Any]:
        """Read a Markdown note by id with optional outgoing links, backlinks, and truncation."""
        return _execute_store_op(
            resolved_vault,
            resolved_db,
            forbidden_roots,
            lambda store: store.read(
                note_id,
                include_links=include_links,
                max_chars=max_chars,
            ),
        )

    @server.tool()
    def memory_upsert(
        note_id: str,
        title: str,
        note_type: str,
        content: str,
        tags: list[str] | None = None,
        aliases: list[str] | None = None,
        links: list[str] | None = None,
        expected_sha256: str | None = None,
        force_new: bool = False,
        reactivate: bool = False,
    ) -> dict[str, Any]:
        """Create or update a Markdown note atomically with duplicate detection and CAS check."""
        return _execute_store_op(
            resolved_vault,
            resolved_db,
            forbidden_roots,
            lambda store: store.upsert(
                note_id=note_id,
                title=title,
                note_type=note_type,
                content=content,
                tags=tags,
                aliases=aliases,
                links=links,
                expected_sha256=expected_sha256,
                force_new=force_new,
                reactivate=reactivate,
            ),
        )

    @server.tool()
    def memory_archive(
        note_id: str,
        reason: str,
        expected_sha256: str | None = None,
    ) -> dict[str, Any]:
        """Archive an active note while preserving its Markdown file and recording archive reason."""
        return _execute_store_op(
            resolved_vault,
            resolved_db,
            forbidden_roots,
            lambda store: store.archive(
                note_id,
                reason,
                expected_sha256=expected_sha256,
            ),
        )

    @server.tool()
    def memory_stats() -> dict[str, Any]:
        """Return active/archived counts, per-type breakdown, DB size, and last sync time."""
        return _execute_store_op(
            resolved_vault,
            resolved_db,
            forbidden_roots,
            lambda store: store.stats(),
        )

    return server


def run_stdio_server(
    vault_root: Path | str,
    db_path: Path | str | None = None,
) -> None:
    """Build the MCP server for the given vault and run it over stdio transport."""
    server = create_mcp_server(vault_root=vault_root, db_path=db_path)
    server.run(transport="stdio")
