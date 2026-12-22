"""Command-line interface for vault-memory-mcp."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

from vault_memory_mcp.consolidation import MemoryStore
from vault_memory_mcp.errors import ERR_INVALID_INPUT, VaultMemoryError


def _resolve_paths(args: argparse.Namespace) -> tuple[Path, Path | None]:
    raw_vault = getattr(args, "vault", None) or os.environ.get("VAULT_MEMORY_ROOT") or "."
    raw_db = getattr(args, "db", None) or os.environ.get("VAULT_MEMORY_DB")
    vault_root = Path(raw_vault).expanduser().resolve()
    db_path = Path(raw_db).expanduser().resolve() if raw_db else None
    return vault_root, db_path


def _print_json(payload: Any) -> None:
    print(json.dumps(payload, indent=2, ensure_ascii=False))


def _handle_reindex(args: argparse.Namespace) -> int:
    vault_root, db_path = _resolve_paths(args)
    with MemoryStore(vault_root, db_path=db_path) as store:
        _print_json(store.reindex())
    return 0


def _handle_search(args: argparse.Namespace) -> int:
    vault_root, db_path = _resolve_paths(args)
    with MemoryStore(vault_root, db_path=db_path) as store:
        result = store.search(
            args.query,
            note_type=args.note_type,
            tags=args.tags,
            status=args.status,
            limit=args.limit,
            snippet_chars=args.snippet_chars,
        )
        _print_json(result)
    return 0


def _handle_list(args: argparse.Namespace) -> int:
    vault_root, db_path = _resolve_paths(args)
    with MemoryStore(vault_root, db_path=db_path) as store:
        result = store.list_recent(
            note_type=args.note_type,
            tags=args.tags,
            status=args.status,
            limit=args.limit,
            snippet_chars=args.snippet_chars,
        )
        _print_json(result)
    return 0


def _handle_read(args: argparse.Namespace) -> int:
    vault_root, db_path = _resolve_paths(args)
    with MemoryStore(vault_root, db_path=db_path) as store:
        result = store.read(
            args.note_id,
            include_links=args.include_links,
            max_chars=args.max_chars,
        )
        _print_json(result)
    return 0


def _handle_upsert(args: argparse.Namespace) -> int:
    vault_root, db_path = _resolve_paths(args)
    if args.content_file is not None:
        content = Path(args.content_file).read_text(encoding="utf-8")
    elif args.content is not None:
        content = args.content
    else:
        raise VaultMemoryError(
            ERR_INVALID_INPUT,
            "Either --content or --content-file is required for upsert.",
        )

    with MemoryStore(vault_root, db_path=db_path) as store:
        result = store.upsert(
            note_id=args.note_id,
            title=args.title,
            note_type=args.note_type,
            content=content,
            tags=args.tags,
            aliases=args.aliases,
            links=args.links,
            expected_sha256=args.expected_sha256,
            force_new=args.force_new,
            reactivate=args.reactivate,
        )
        _print_json(result)
    return 0


def _handle_archive(args: argparse.Namespace) -> int:
    vault_root, db_path = _resolve_paths(args)
    with MemoryStore(vault_root, db_path=db_path) as store:
        result = store.archive(
            args.note_id,
            args.reason,
            expected_sha256=args.expected_sha256,
        )
        _print_json(result)
    return 0


def _handle_stats(args: argparse.Namespace) -> int:
    vault_root, db_path = _resolve_paths(args)
    with MemoryStore(vault_root, db_path=db_path) as store:
        _print_json(store.stats())
    return 0


def _handle_mcp_serve(args: argparse.Namespace) -> int:
    vault_root, db_path = _resolve_paths(args)
    from vault_memory_mcp.mcp_server import run_stdio_server

    run_stdio_server(vault_root=vault_root, db_path=db_path)
    return 0


def _handle_eval(args: argparse.Namespace) -> int:
    candidates = [
        Path.cwd() / "evals" / "run_eval.py",
        Path(__file__).resolve().parents[2] / "evals" / "run_eval.py",
    ]
    eval_script = next((p for p in candidates if p.is_file()), None)
    if eval_script is None:
        print("evals/run_eval.py was not found.", file=sys.stderr)
        return 1
    forward_args = list(args.eval_args or [])
    if forward_args and forward_args[0] == "--":
        forward_args = forward_args[1:]
    proc = subprocess.run([sys.executable, str(eval_script), *forward_args], check=False)
    return int(proc.returncode)


def build_parser() -> argparse.ArgumentParser:
    """Construct the CLI argument parser."""
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "--vault",
        default=argparse.SUPPRESS,
        help="Path to the Markdown vault root (defaults to VAULT_MEMORY_ROOT or '.').",
    )
    common.add_argument(
        "--db",
        default=argparse.SUPPRESS,
        help="Optional path to the SQLite index database.",
    )

    parser = argparse.ArgumentParser(
        prog="vault-memory-mcp",
        description="Local-first Markdown persistent memory CLI and MCP server.",
    )
    parser.add_argument(
        "--vault",
        default=None,
        help="Path to the Markdown vault root (defaults to VAULT_MEMORY_ROOT or '.').",
    )
    parser.add_argument(
        "--db",
        default=None,
        help="Optional path to the SQLite index database.",
    )

    subparsers = parser.add_subparsers(dest="command", required=True)

    p_reindex = subparsers.add_parser(
        "reindex", parents=[common], help="Incrementally re-index the vault."
    )
    p_reindex.set_defaults(handler=_handle_reindex)

    p_search = subparsers.add_parser("search", parents=[common], help="Search indexed notes.")
    p_search.add_argument("query", help="Search query string.")
    p_search.add_argument("--type", dest="note_type", default=None, help="Filter by note type.")
    p_search.add_argument(
        "--tag", dest="tags", action="append", default=None, help="Required tag (repeatable)."
    )
    p_search.add_argument(
        "--status",
        default="active",
        choices=["active", "archived", "all"],
        help="Filter by status (default: active).",
    )
    p_search.add_argument("--limit", type=int, default=5, help="Maximum results to return.")
    p_search.add_argument(
        "--snippet-chars", type=int, default=240, help="Maximum snippet character length."
    )
    p_search.set_defaults(handler=_handle_search)

    p_list = subparsers.add_parser(
        "list", parents=[common], help="List indexed notes ordered by most recently updated."
    )
    p_list.add_argument("--type", dest="note_type", default=None, help="Filter by note type.")
    p_list.add_argument(
        "--tag", dest="tags", action="append", default=None, help="Required tag (repeatable)."
    )
    p_list.add_argument(
        "--status",
        default="active",
        choices=["active", "archived", "all"],
        help="Filter by status (default: active).",
    )
    p_list.add_argument("--limit", type=int, default=10, help="Maximum results to return.")
    p_list.add_argument(
        "--snippet-chars", type=int, default=240, help="Maximum snippet character length."
    )
    p_list.set_defaults(handler=_handle_list)

    p_read = subparsers.add_parser("read", parents=[common], help="Read a note by id.")
    p_read.add_argument("note_id", help="Target note identifier.")
    p_read.add_argument(
        "--no-links",
        dest="include_links",
        action="store_false",
        default=True,
        help="Omit outgoing links and backlinks.",
    )
    p_read.add_argument(
        "--max-chars", type=int, default=4000, help="Maximum content characters to return."
    )
    p_read.set_defaults(handler=_handle_read)

    p_upsert = subparsers.add_parser(
        "upsert", parents=[common], help="Create or update a Markdown note."
    )
    p_upsert.add_argument("--id", dest="note_id", required=True, help="Note identifier.")
    p_upsert.add_argument("--title", required=True, help="Note title.")
    p_upsert.add_argument("--type", dest="note_type", required=True, help="Note type.")
    p_upsert.add_argument("--content", default=None, help="Markdown body content.")
    p_upsert.add_argument(
        "--content-file", default=None, help="Read Markdown body content from a file."
    )
    p_upsert.add_argument(
        "--tag", dest="tags", action="append", default=None, help="Tag (repeatable)."
    )
    p_upsert.add_argument(
        "--alias", dest="aliases", action="append", default=None, help="Alias (repeatable)."
    )
    p_upsert.add_argument(
        "--link", dest="links", action="append", default=None, help="Related note link."
    )
    p_upsert.add_argument(
        "--expected-sha256", default=None, help="Expected current SHA-256 for CAS updates."
    )
    p_upsert.add_argument(
        "--force-new",
        action="store_true",
        default=False,
        help="Bypass duplicate guard when creating a new note.",
    )
    p_upsert.add_argument(
        "--reactivate",
        action="store_true",
        default=False,
        help="Reactivate an archived note when updating it.",
    )
    p_upsert.set_defaults(handler=_handle_upsert)

    p_archive = subparsers.add_parser(
        "archive", parents=[common], help="Archive an existing note."
    )
    p_archive.add_argument("note_id", help="Note identifier to archive.")
    p_archive.add_argument("--reason", required=True, help="Reason for archiving the note.")
    p_archive.add_argument(
        "--expected-sha256", default=None, help="Expected current SHA-256 for CAS archiving."
    )
    p_archive.set_defaults(handler=_handle_archive)

    p_stats = subparsers.add_parser(
        "stats", parents=[common], help="Show vault and index statistics."
    )
    p_stats.set_defaults(handler=_handle_stats)

    p_serve = subparsers.add_parser(
        "mcp-serve", parents=[common], help="Run the MCP stdio server."
    )
    p_serve.set_defaults(handler=_handle_mcp_serve)

    p_eval = subparsers.add_parser(
        "eval", parents=[common], help="Run the retrieval evaluation suite."
    )
    p_eval.add_argument("eval_args", nargs=argparse.REMAINDER, help="Arguments for run_eval.py.")
    p_eval.set_defaults(handler=_handle_eval)

    return parser


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint."""
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.handler(args))
    except VaultMemoryError as exc:
        print(json.dumps(exc.to_dict(), indent=2, ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
