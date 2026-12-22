"""Markdown vault storage, frontmatter serialization, path safety, and wikilinks."""

from __future__ import annotations

import hashlib
import os
import re
import stat
import tempfile
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import yaml

from vault_memory_mcp.errors import (
    ERR_CONFLICT,
    ERR_INVALID_INPUT,
    ERR_INVALID_PATH,
    ERR_NOT_FOUND,
    VaultMemoryError,
)

if os.name == "nt":
    import msvcrt
else:
    import fcntl

NOTE_TYPE_FOLDERS: dict[str, str] = {
    "project": "projects",
    "decision": "decisions",
    "preference": "preferences",
    "log": "logs",
}

VALID_STATUSES: tuple[str, ...] = ("active", "archived")

NOTE_ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_-]{0,127}$")
WIKILINK_PATTERN = re.compile(r"\[\[([^\]|]+?)(?:\|[^\]]+?)?\]\]")

_FORBIDDEN_PATH_SUBSTRINGS: tuple[str, ...] = ("..", "/", "\\", ":", "\x00")
RESERVED_FRONTMATTER_KEYS: frozenset[str] = frozenset(
    {
        "id",
        "type",
        "title",
        "status",
        "tags",
        "aliases",
        "updated_at",
        "archived_at",
        "archive_reason",
    }
)
LOCK_DIR_NAME = ".vault_memory_locks"
_THREAD_LOCKS_GUARD = threading.Lock()
_THREAD_LOCKS: dict[tuple[str, str], threading.Lock] = {}


def _get_thread_lock(vault_root: Path, note_id: str) -> threading.Lock:
    key = (str(vault_root.resolve()), note_id)
    with _THREAD_LOCKS_GUARD:
        lock = _THREAD_LOCKS.get(key)
        if lock is None:
            lock = threading.Lock()
            _THREAD_LOCKS[key] = lock
        return lock


@contextmanager
def note_lock(vault_root: Path, note_id: str, *, timeout: float = 10.0) -> Iterator[None]:
    """Acquire an in-process and cross-process exclusive lock for a single note id."""
    safe_id = validate_note_id(note_id)
    thread_lock = _get_thread_lock(vault_root, safe_id)
    deadline = time.monotonic() + max(0.0, timeout)

    if not thread_lock.acquire(timeout=max(0.0, timeout)):
        raise VaultMemoryError(
            ERR_CONFLICT,
            f"Timed out waiting for lock on note {safe_id!r}.",
            {"note_id": safe_id},
        )

    lock_dir = vault_root.resolve() / LOCK_DIR_NAME
    lock_dir.mkdir(parents=True, exist_ok=True)
    lock_path = lock_dir / f"{safe_id}.lock"
    fh = None
    os_locked = False
    try:
        fh = lock_path.open("a+b")
        fh.seek(0, os.SEEK_END)
        if fh.tell() == 0:
            fh.write(b"\x00")
            fh.flush()
        fh.seek(0)
        fd = fh.fileno()

        while True:
            try:
                if os.name == "nt":
                    fh.seek(0)
                    msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                else:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                os_locked = True
                break
            except OSError as exc:
                if time.monotonic() >= deadline:
                    raise VaultMemoryError(
                        ERR_CONFLICT,
                        f"Timed out waiting for file lock on note {safe_id!r}.",
                        {"note_id": safe_id},
                    ) from exc
                time.sleep(0.01)

        yield
    finally:
        if fh is not None:
            try:
                if os_locked:
                    if os.name == "nt":
                        fh.seek(0)
                        msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
                    else:
                        fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
            except OSError:
                pass
            finally:
                fh.close()
        thread_lock.release()


@dataclass(slots=True)
class NoteRecord:
    """Parsed representation of a Markdown memory note on disk."""

    id: str
    note_type: str
    title: str
    status: str
    tags: list[str]
    aliases: list[str]
    updated_at: str
    body: str
    path: Path
    rel_path: str
    sha256: str
    mtime_ns: int
    size_bytes: int
    outgoing_links: list[str]
    archived_at: str | None = None
    archive_reason: str | None = None
    extra_frontmatter: dict[str, Any] = field(default_factory=dict)

    def to_metadata(self) -> dict[str, Any]:
        """Return a JSON-serializable metadata dictionary matching the frontmatter schema."""
        meta: dict[str, Any] = {
            "id": self.id,
            "type": self.note_type,
            "title": self.title,
            "status": self.status,
            "tags": list(self.tags),
            "aliases": list(self.aliases),
            "updated_at": self.updated_at,
        }
        if self.status == "archived":
            meta["archived_at"] = self.archived_at
            meta["archive_reason"] = self.archive_reason
        return meta


def utc_now_iso() -> str:
    """Return the current UTC timestamp in ISO-8601 Z format."""
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def normalize_newlines(text: str) -> str:
    """Normalize CRLF and CR line endings to LF."""
    return text.replace("\r\n", "\n").replace("\r", "\n")


def validate_note_type(note_type: str) -> str:
    """Validate note_type and return its corresponding vault subfolder name."""
    if not isinstance(note_type, str) or note_type not in NOTE_TYPE_FOLDERS:
        raise VaultMemoryError(
            ERR_INVALID_INPUT,
            f"Unsupported note_type {note_type!r}. Expected one of: {', '.join(NOTE_TYPE_FOLDERS)}.",
            {"note_type": note_type, "allowed_types": list(NOTE_TYPE_FOLDERS.keys())},
        )
    return NOTE_TYPE_FOLDERS[note_type]


def validate_note_id(note_id: str) -> str:
    """Validate note_id against path-traversal patterns and the allowed identifier regex."""
    if not isinstance(note_id, str):
        raise VaultMemoryError(
            ERR_INVALID_INPUT,
            "note_id must be a string.",
            {"note_id": note_id},
        )
    for bad in _FORBIDDEN_PATH_SUBSTRINGS:
        if bad in note_id:
            raise VaultMemoryError(
                ERR_INVALID_PATH,
                f"note_id contains forbidden path sequence {bad!r}.",
                {"note_id": note_id},
            )
    if not NOTE_ID_PATTERN.fullmatch(note_id):
        raise VaultMemoryError(
            ERR_INVALID_INPUT,
            "note_id must match ^[a-z0-9][a-z0-9_-]{0,127}$.",
            {"note_id": note_id},
        )
    return note_id


def resolve_note_path(vault_root: Path, note_type: str, note_id: str) -> Path:
    """Safely resolve a note file path inside the vault root directory."""
    folder = validate_note_type(note_type)
    safe_id = validate_note_id(note_id)
    root_resolved = vault_root.resolve()
    target = (root_resolved / folder / f"{safe_id}.md").resolve()
    if not target.is_relative_to(root_resolved):
        raise VaultMemoryError(
            ERR_INVALID_PATH,
            "Resolved note path escapes the vault root.",
            {"note_id": note_id, "path": str(target)},
        )
    return target


def _is_reparse_or_symlink(entry: os.DirEntry[str], st: os.stat_result) -> bool:
    """Return True if a directory entry is a symlink or Windows reparse point (e.g. junction)."""
    if entry.is_symlink():
        return True
    reparse_flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
    return bool(reparse_flag and (getattr(st, "st_file_attributes", 0) & reparse_flag))


def _stat_is_reparse_or_symlink(st: os.stat_result) -> bool:
    """Return True if an lstat result represents a symlink or Windows reparse point."""
    if stat.S_ISLNK(st.st_mode):
        return True
    reparse_flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
    return bool(reparse_flag and (getattr(st, "st_file_attributes", 0) & reparse_flag))


def _has_hidden_segment(parts: tuple[str, ...]) -> bool:
    return any(part.startswith(".") for part in parts)


def iter_vault_note_entries(vault_root: Path) -> list[tuple[Path, str, int, int]]:
    """Recursively return sorted (path, rel_path, mtime_ns, size_bytes) for Markdown notes.

    Walks projects/, decisions/, preferences/, and logs/, skipping hidden directories
    and symlinks/reparse points that resolve outside the vault or into hidden folders.
    """
    root_resolved = vault_root.resolve()
    visited_dirs: set[Path] = set()
    seen_files: dict[str, tuple[Path, str, int, int]] = {}

    for folder in NOTE_TYPE_FOLDERS.values():
        folder_path = root_resolved / folder
        try:
            folder_st = os.lstat(folder_path)
        except OSError:
            continue
        if _stat_is_reparse_or_symlink(folder_st):
            try:
                folder_resolved = folder_path.resolve()
                if not folder_resolved.is_dir():
                    continue
            except OSError:
                continue
            if not folder_resolved.is_relative_to(root_resolved):
                continue
            folder_rel_parts = folder_resolved.relative_to(root_resolved).parts
            if _has_hidden_segment(folder_rel_parts):
                continue
            folder_rel = "/".join(folder_rel_parts)
        elif stat.S_ISDIR(folder_st.st_mode):
            folder_resolved = folder_path
            folder_rel = folder
        else:
            continue

        stack: list[tuple[Path, str]] = [(folder_resolved, folder_rel)]
        while stack:
            current_dir, current_rel = stack.pop()
            if current_dir in visited_dirs:
                continue
            visited_dirs.add(current_dir)
            try:
                with os.scandir(current_dir) as it:
                    entries = list(it)
            except OSError:
                continue

            for entry in entries:
                try:
                    st = entry.stat(follow_symlinks=False)
                except OSError:
                    continue

                if _is_reparse_or_symlink(entry, st):
                    try:
                        target = Path(entry.path).resolve()
                    except OSError:
                        continue
                    if not target.is_relative_to(root_resolved):
                        continue
                    rel_parts = target.relative_to(root_resolved).parts
                    try:
                        if target.is_dir():
                            if not _has_hidden_segment(rel_parts):
                                stack.append((target, "/".join(rel_parts)))
                        elif (
                            target.is_file()
                            and target.suffix.lower() == ".md"
                            and not _has_hidden_segment(rel_parts[:-1])
                        ):
                            target_stat = target.stat()
                            rel_path = "/".join(rel_parts)
                            seen_files.setdefault(
                                rel_path,
                                (
                                    target,
                                    rel_path,
                                    target_stat.st_mtime_ns,
                                    target_stat.st_size,
                                ),
                            )
                    except OSError:
                        continue
                elif stat.S_ISDIR(st.st_mode):
                    if not entry.name.startswith("."):
                        stack.append((Path(entry.path), f"{current_rel}/{entry.name}"))
                elif stat.S_ISREG(st.st_mode) and entry.name.lower().endswith(".md"):
                    rel_path = f"{current_rel}/{entry.name}"
                    seen_files.setdefault(
                        rel_path,
                        (Path(entry.path), rel_path, st.st_mtime_ns, st.st_size),
                    )

    return [seen_files[key] for key in sorted(seen_files)]


def find_note_path(vault_root: Path, note_id: str) -> Path | None:
    """Locate an existing note by filename across typed vault folders and subfolders."""
    safe_id = validate_note_id(note_id)
    root_resolved = vault_root.resolve()
    for folder in NOTE_TYPE_FOLDERS.values():
        candidate = root_resolved / folder / f"{safe_id}.md"
        try:
            if candidate.is_file():
                resolved = candidate.resolve()
                if resolved.is_relative_to(root_resolved):
                    rel_parts = resolved.relative_to(root_resolved).parts
                    if not _has_hidden_segment(rel_parts[:-1]):
                        return resolved
        except OSError:
            continue
    for path in iter_vault_note_files(root_resolved):
        if path.stem == safe_id:
            return path
    return None


def iter_vault_note_files(vault_root: Path) -> list[Path]:
    """Return sorted Markdown note paths recursively across all four typed vault folders."""
    return [path for path, _, _, _ in iter_vault_note_entries(vault_root)]


def normalize_str_list(values: list[str] | tuple[str, ...] | None) -> list[str]:
    """Normalize an optional sequence of strings by stripping and deduplicating in order."""
    if values is None:
        return []
    if isinstance(values, str) or not isinstance(values, (list, tuple)):
        raise VaultMemoryError(
            ERR_INVALID_INPUT,
            "Expected a list of strings.",
            {"value": values},
        )
    seen: set[str] = set()
    result: list[str] = []
    for item in values:
        if not isinstance(item, str):
            raise VaultMemoryError(
                ERR_INVALID_INPUT,
                "All list items must be strings.",
                {"item": item},
            )
        cleaned = item.strip()
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            result.append(cleaned)
    return result


def extract_wikilinks(text: str) -> list[str]:
    """Extract deduplicated [[target]] or [[target|label]] targets in order of appearance."""
    seen: set[str] = set()
    targets: list[str] = []
    for match in WIKILINK_PATTERN.finditer(text):
        target = match.group(1).strip()
        if target and target not in seen:
            seen.add(target)
            targets.append(target)
    return targets


def append_related_links(body: str, links: list[str] | None) -> str:
    """Append missing wikilinks under a '## Related' section in the note body."""
    normalized_body = normalize_newlines(body).strip("\n")
    requested = normalize_str_list(links)
    if not requested:
        return normalized_body

    existing_lower = {link.lower() for link in extract_wikilinks(normalized_body)}
    missing = [link for link in requested if link.lower() not in existing_lower]
    if not missing:
        return normalized_body

    bullets = "\n".join(f"- [[{link}]]" for link in missing)
    if not normalized_body:
        return f"## Related\n{bullets}"
    if re.search(r"(?m)^##\s+Related\s*$", normalized_body):
        return f"{normalized_body}\n{bullets}"
    return f"{normalized_body}\n\n## Related\n{bullets}"


def compute_file_sha256(path: Path) -> str:
    """Compute SHA-256 hex digest from raw file bytes on disk."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def atomic_write_text(path: Path, text: str) -> str:
    """Atomically write UTF-8 LF-normalized text to disk and return its raw byte SHA-256."""
    normalized = normalize_newlines(text)
    if normalized and not normalized.endswith("\n"):
        normalized += "\n"

    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            newline="\n",
            dir=path.parent,
            prefix=f".{path.stem}.",
            suffix=".tmp",
            delete=False,
        ) as handle:
            tmp_path = handle.name
            handle.write(normalized)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
        tmp_path = None
    finally:
        if tmp_path is not None and os.path.exists(tmp_path):
            try:
                os.unlink(tmp_path)
            except OSError:
                pass

    return compute_file_sha256(path)


def _normalize_timestamp(value: Any, field_name: str) -> str:
    """Convert YAML-parsed timestamps (datetime/date/str) to ISO-8601 UTC '...Z' strings."""
    if isinstance(value, datetime):
        dt = value if value.tzinfo is not None else value.replace(tzinfo=UTC)
        return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    if isinstance(value, date):
        return f"{value.isoformat()}T00:00:00Z"
    if isinstance(value, str) and value.strip():
        return value.strip()
    raise VaultMemoryError(
        ERR_INVALID_INPUT,
        f"Frontmatter field {field_name!r} must be a non-empty ISO-8601 timestamp.",
        {"field": field_name, "value": repr(value)},
    )


def serialize_note(
    *,
    note_id: str,
    note_type: str,
    title: str,
    status: str,
    tags: list[str],
    aliases: list[str],
    updated_at: str,
    body: str,
    archived_at: str | None = None,
    archive_reason: str | None = None,
    extra_frontmatter: dict[str, Any] | None = None,
) -> str:
    """Serialize note metadata and Markdown body with deterministic YAML frontmatter."""
    validate_note_id(note_id)
    validate_note_type(note_type)
    if status not in VALID_STATUSES:
        raise VaultMemoryError(
            ERR_INVALID_INPUT,
            f"Invalid status {status!r}. Expected 'active' or 'archived'.",
            {"status": status},
        )
    if not isinstance(title, str) or not title.strip():
        raise VaultMemoryError(
            ERR_INVALID_INPUT,
            "title must be a non-empty string.",
            {"title": title},
        )

    frontmatter: dict[str, Any] = {
        "id": note_id,
        "type": note_type,
        "title": title.strip(),
        "status": status,
        "tags": normalize_str_list(tags),
        "aliases": normalize_str_list(aliases),
        "updated_at": _normalize_timestamp(updated_at, "updated_at"),
    }
    if status == "archived":
        frontmatter["archived_at"] = _normalize_timestamp(
            archived_at or utc_now_iso(), "archived_at"
        )
        if not isinstance(archive_reason, str) or not archive_reason.strip():
            raise VaultMemoryError(
                ERR_INVALID_INPUT,
                "archive_reason must be a non-empty string for archived notes.",
                {"note_id": note_id},
            )
        frontmatter["archive_reason"] = archive_reason.strip()
    if extra_frontmatter:
        for key, value in extra_frontmatter.items():
            if key not in RESERVED_FRONTMATTER_KEYS:
                frontmatter[key] = value

    dumped_yaml = yaml.safe_dump(
        frontmatter,
        sort_keys=False,
        allow_unicode=True,
        default_flow_style=False,
    ).rstrip("\n")
    clean_body = normalize_newlines(body).strip("\n")
    if clean_body:
        return f"---\n{dumped_yaml}\n---\n\n{clean_body}\n"
    return f"---\n{dumped_yaml}\n---\n"


def parse_note_markdown(raw_text: str, *, source_path: str = "<memory>") -> tuple[dict[str, Any], str]:
    """Parse YAML frontmatter and Markdown body from note text."""
    normalized = normalize_newlines(raw_text)
    if not normalized.startswith("---\n"):
        raise VaultMemoryError(
            ERR_INVALID_INPUT,
            f"Missing YAML frontmatter opening delimiter in {source_path}.",
            {"path": source_path},
        )

    rest = normalized[4:]
    closing_idx = rest.find("\n---\n")
    if closing_idx != -1:
        yaml_block = rest[:closing_idx]
        body = rest[closing_idx + 5 :]
    elif rest.endswith("\n---"):
        yaml_block = rest[:-4]
        body = ""
    elif rest.startswith("---\n"):
        yaml_block = ""
        body = rest[4:]
    else:
        raise VaultMemoryError(
            ERR_INVALID_INPUT,
            f"Missing YAML frontmatter closing delimiter in {source_path}.",
            {"path": source_path},
        )

    try:
        parsed = yaml.safe_load(yaml_block)
    except yaml.YAMLError as exc:
        raise VaultMemoryError(
            ERR_INVALID_INPUT,
            f"Invalid YAML frontmatter in {source_path}: {exc}",
            {"path": source_path},
        ) from exc

    if not isinstance(parsed, dict):
        raise VaultMemoryError(
            ERR_INVALID_INPUT,
            f"YAML frontmatter must be a mapping in {source_path}.",
            {"path": source_path},
        )

    required_fields = ("id", "type", "title", "status", "tags", "aliases", "updated_at")
    missing = [field for field in required_fields if field not in parsed]
    if missing:
        raise VaultMemoryError(
            ERR_INVALID_INPUT,
            f"Missing required frontmatter fields {missing} in {source_path}.",
            {"path": source_path, "missing_fields": missing},
        )

    note_id = validate_note_id(parsed["id"])
    note_type = parsed["type"]
    validate_note_type(note_type)

    title = parsed["title"]
    if not isinstance(title, str) or not title.strip():
        raise VaultMemoryError(
            ERR_INVALID_INPUT,
            f"Frontmatter 'title' must be a non-empty string in {source_path}.",
            {"path": source_path},
        )

    status = parsed["status"]
    if status not in VALID_STATUSES:
        raise VaultMemoryError(
            ERR_INVALID_INPUT,
            f"Invalid frontmatter 'status' {status!r} in {source_path}.",
            {"path": source_path, "status": status},
        )

    tags = normalize_str_list(parsed["tags"])
    aliases = normalize_str_list(parsed["aliases"])
    updated_at = _normalize_timestamp(parsed["updated_at"], "updated_at")

    archived_at: str | None = None
    archive_reason: str | None = None
    if status == "archived":
        if "archived_at" not in parsed or "archive_reason" not in parsed:
            raise VaultMemoryError(
                ERR_INVALID_INPUT,
                f"Archived note {source_path} must include 'archived_at' and 'archive_reason'.",
                {"path": source_path},
            )
        archived_at = _normalize_timestamp(parsed["archived_at"], "archived_at")
        raw_reason = parsed["archive_reason"]
        if not isinstance(raw_reason, str) or not raw_reason.strip():
            raise VaultMemoryError(
                ERR_INVALID_INPUT,
                f"Archived note {source_path} must have a non-empty 'archive_reason'.",
                {"path": source_path},
            )
        archive_reason = raw_reason.strip()

    extra_frontmatter = {
        key: value for key, value in parsed.items() if key not in RESERVED_FRONTMATTER_KEYS
    }
    meta: dict[str, Any] = {
        "id": note_id,
        "type": note_type,
        "title": title.strip(),
        "status": status,
        "tags": tags,
        "aliases": aliases,
        "updated_at": updated_at,
        "archived_at": archived_at,
        "archive_reason": archive_reason,
        "extra_frontmatter": extra_frontmatter,
    }
    clean_body = body.lstrip("\n").rstrip("\n")
    return meta, clean_body


def load_note_file(vault_root: Path, note_path: Path) -> NoteRecord:
    """Read and parse a Markdown note file on disk into a NoteRecord."""
    root_resolved = vault_root.resolve()
    resolved_path = note_path.resolve()
    if not resolved_path.is_relative_to(root_resolved):
        raise VaultMemoryError(
            ERR_INVALID_PATH,
            "Note path escapes the vault root.",
            {"path": str(resolved_path)},
        )
    rel_path = resolved_path.relative_to(root_resolved).as_posix()
    if not resolved_path.is_file():
        raise VaultMemoryError(
            ERR_NOT_FOUND,
            f"Note file not found: {rel_path}",
            {"path": rel_path},
        )

    raw_bytes = resolved_path.read_bytes()
    sha256 = hashlib.sha256(raw_bytes).hexdigest()
    stat_res = resolved_path.stat()
    raw_text = raw_bytes.decode("utf-8")
    meta, body = parse_note_markdown(raw_text, source_path=rel_path)

    return NoteRecord(
        id=meta["id"],
        note_type=meta["type"],
        title=meta["title"],
        status=meta["status"],
        tags=meta["tags"],
        aliases=meta["aliases"],
        updated_at=meta["updated_at"],
        body=body,
        path=resolved_path,
        rel_path=rel_path,
        sha256=sha256,
        mtime_ns=stat_res.st_mtime_ns,
        size_bytes=stat_res.st_size,
        outgoing_links=extract_wikilinks(body),
        archived_at=meta["archived_at"],
        archive_reason=meta["archive_reason"],
        extra_frontmatter=dict(meta.get("extra_frontmatter", {})),
    )


def ensure_vault_dirs(vault_root: Path) -> None:
    """Ensure the vault root and its four typed subfolders exist."""
    vault_root.mkdir(parents=True, exist_ok=True)
    for folder in NOTE_TYPE_FOLDERS.values():
        (vault_root / folder).mkdir(parents=True, exist_ok=True)
