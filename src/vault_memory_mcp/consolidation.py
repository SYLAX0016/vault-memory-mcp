"""High-level MemoryStore service: search, read, deduplicating upsert, archive, and stats."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Self

from vault_memory_mcp.errors import (
    ERR_CONFLICT,
    ERR_INVALID_INPUT,
    ERR_NOT_FOUND,
    ERR_POTENTIAL_DUPLICATE,
    VaultMemoryError,
)
from vault_memory_mcp.index import VaultIndex, extract_query_tokens
from vault_memory_mcp.vault import (
    append_related_links,
    atomic_write_text,
    compute_file_sha256,
    ensure_vault_dirs,
    find_note_path,
    load_note_file,
    normalize_str_list,
    note_lock,
    resolve_note_path,
    serialize_note,
    utc_now_iso,
    validate_note_id,
    validate_note_type,
)


def _token_set(text: str) -> set[str]:
    return {tok.lower() for tok in extract_query_tokens(text, strip_stopwords=True)}


def _compute_duplicate_similarity(
    *,
    input_title: str,
    input_tags: list[str],
    input_aliases: list[str],
    cand_title: str,
    cand_tags: list[str],
    cand_aliases: list[str],
) -> tuple[bool, float]:
    """Compute non-stopword token overlap and decide whether a candidate is a near-duplicate."""
    in_title_tokens = _token_set(input_title)
    cand_title_tokens = _token_set(cand_title)
    in_all_tokens = _token_set(" ".join([input_title, *input_tags, *input_aliases]))
    cand_all_tokens = _token_set(" ".join([cand_title, *cand_tags, *cand_aliases]))

    if not in_all_tokens or not cand_all_tokens:
        return False, 0.0

    common_all = in_all_tokens & cand_all_tokens
    union_all = in_all_tokens | cand_all_tokens
    jaccard_all = len(common_all) / len(union_all)
    overlap_all = len(common_all) / min(len(in_all_tokens), len(cand_all_tokens))

    jaccard_title = 0.0
    overlap_title = 0.0
    common_title_count = 0
    if in_title_tokens and cand_title_tokens:
        common_title = in_title_tokens & cand_title_tokens
        common_title_count = len(common_title)
        jaccard_title = common_title_count / len(in_title_tokens | cand_title_tokens)
        overlap_title = common_title_count / min(len(in_title_tokens), len(cand_title_tokens))

    is_dup = (
        jaccard_title >= 0.5
        or (jaccard_all >= 0.45 and len(common_all) >= 2)
        or (overlap_title >= 0.75 and common_title_count >= 2)
        or (overlap_all >= 0.75 and len(common_all) >= 3)
    )
    similarity = max(jaccard_title, jaccard_all)
    return is_dup, similarity


class MemoryStore:
    """Service coordinating Markdown vault writes, consolidation checks, and FTS5 indexing."""

    def __init__(self, vault_root: Path | str, db_path: Path | str | None = None) -> None:
        self.vault_root = Path(vault_root).resolve()
        self.index = VaultIndex(self.vault_root, db_path=db_path)

    def __enter__(self) -> Self:
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        self.close()

    def close(self) -> None:
        """Close the underlying index database connection."""
        self.index.close()

    def reindex(self) -> dict[str, int]:
        """Run incremental sync across the vault and return sync counts."""
        return self.index.sync()

    def search(
        self,
        query: str,
        *,
        note_type: str | None = None,
        tags: list[str] | None = None,
        status: str = "active",
        limit: int = 5,
        snippet_chars: int = 240,
    ) -> dict[str, Any]:
        """Search indexed notes and return bounded results plus total indexed count."""
        self.index.sync()
        results = self.index.search(
            query,
            note_type=note_type,
            tags=tags,
            status=status,
            limit=limit,
            snippet_chars=snippet_chars,
        )
        return {
            "results": results,
            "total_indexed": self.index.total_indexed(),
            "skipped_errors": list(self.index.last_sync_errors),
        }

    def list_recent(
        self,
        *,
        note_type: str | None = None,
        tags: list[str] | None = None,
        status: str = "active",
        limit: int = 10,
        snippet_chars: int = 240,
    ) -> dict[str, Any]:
        """List indexed notes ordered by updated_at descending plus total indexed count."""
        self.index.sync()
        results = self.index.list_recent(
            note_type=note_type,
            tags=tags,
            status=status,
            limit=limit,
            snippet_chars=snippet_chars,
        )
        return {
            "results": results,
            "total_indexed": self.index.total_indexed(),
            "skipped_errors": list(self.index.last_sync_errors),
        }

    def _raise_if_duplicate_id(self, safe_id: str) -> None:
        """Abort writes if multiple vault files claim the same note id."""
        dup_paths = self.index.last_sync_duplicate_ids.get(safe_id)
        if dup_paths:
            raise VaultMemoryError(
                ERR_CONFLICT,
                (
                    f"Duplicate note id {safe_id!r} found in multiple files: "
                    f"{', '.join(dup_paths)}. Resolve duplicates before writing."
                ),
                {"note_id": safe_id, "paths": list(dup_paths)},
            )

    def _resolve_existing_note_path(self, safe_id: str, *, sync: bool = True) -> Path | None:
        """Locate an existing note by filename (if its id matches), else via the SQLite index."""
        direct = find_note_path(self.vault_root, safe_id)
        if direct is not None:
            direct_record = load_note_file(self.vault_root, direct)
            if direct_record.id == safe_id:
                return direct
        if sync:
            self.index.sync()
        meta = self.index.get_note_meta(safe_id)
        if meta is None:
            return None
        candidate = (self.vault_root / meta["path"]).resolve()
        if candidate.is_relative_to(self.vault_root) and candidate.is_file():
            candidate_record = load_note_file(self.vault_root, candidate)
            if candidate_record.id == safe_id:
                return candidate
        return None

    def read(
        self,
        note_id: str,
        *,
        include_links: bool = True,
        max_chars: int = 4000,
    ) -> dict[str, Any]:
        """Read a note by id, optionally including outgoing wikilinks and backlinks."""
        safe_id = validate_note_id(note_id)
        note_path = self._resolve_existing_note_path(safe_id)
        if note_path is None:
            raise VaultMemoryError(
                ERR_NOT_FOUND,
                f"Note {safe_id!r} was not found.",
                {"note_id": safe_id},
            )

        record = load_note_file(self.vault_root, note_path)
        content = record.body
        truncated = False
        if max_chars is not None and max_chars >= 0 and len(content) > max_chars:
            content = content[:max_chars]
            truncated = True

        outgoing_links: list[str] = []
        backlinks: list[str] = []
        if include_links:
            self.index.sync()
            outgoing_links = list(record.outgoing_links)
            backlinks = self.index.get_backlinks(
                record.id, title=record.title, aliases=record.aliases
            )

        return {
            "id": record.id,
            "metadata": record.to_metadata(),
            "content": content,
            "sha256": record.sha256,
            "truncated": truncated,
            "outgoing_links": outgoing_links,
            "backlinks": backlinks,
        }

    def upsert(
        self,
        note_id: str,
        title: str,
        note_type: str,
        content: str,
        *,
        tags: list[str] | None = None,
        aliases: list[str] | None = None,
        links: list[str] | None = None,
        expected_sha256: str | None = None,
        force_new: bool = False,
        reactivate: bool = False,
    ) -> dict[str, Any]:
        """Create or update a note atomically with locking, duplicate guard, and CAS sha256."""
        safe_id = validate_note_id(note_id)
        validate_note_type(note_type)
        if not isinstance(title, str) or not title.strip():
            raise VaultMemoryError(
                ERR_INVALID_INPUT,
                "title must be a non-empty string.",
                {"note_id": safe_id},
            )
        if not isinstance(content, str):
            raise VaultMemoryError(
                ERR_INVALID_INPUT,
                "content must be a string.",
                {"note_id": safe_id},
            )

        requested_tags = normalize_str_list(tags) if tags is not None else None
        requested_aliases = normalize_str_list(aliases) if aliases is not None else None
        clean_links = normalize_str_list(links)

        with note_lock(self.vault_root, safe_id):
            self.index.sync()
            self._raise_if_duplicate_id(safe_id)
            existing_path = self._resolve_existing_note_path(safe_id, sync=False)
            if existing_path is not None:
                existing = load_note_file(self.vault_root, existing_path)
                if existing.note_type != note_type:
                    raise VaultMemoryError(
                        ERR_INVALID_INPUT,
                        (
                            f"Existing note {safe_id!r} has type {existing.note_type!r}; "
                            f"cannot change type to {note_type!r}."
                        ),
                        {
                            "note_id": safe_id,
                            "existing_type": existing.note_type,
                            "requested_type": note_type,
                        },
                    )
                if expected_sha256 is not None and existing.sha256 != expected_sha256:
                    raise VaultMemoryError(
                        ERR_CONFLICT,
                        f"SHA-256 mismatch when updating note {safe_id!r}.",
                        {
                            "note_id": safe_id,
                            "expected_sha256": expected_sha256,
                            "current_sha256": existing.sha256,
                        },
                    )
                if existing.status == "archived" and not reactivate:
                    raise VaultMemoryError(
                        ERR_CONFLICT,
                        (
                            f"Note {safe_id!r} is archived. Pass reactivate=True to reactivate "
                            "and update it."
                        ),
                        {
                            "note_id": safe_id,
                            "status": existing.status,
                            "archived_at": existing.archived_at,
                        },
                    )
                target_path = existing_path
                action = "updated"
                if existing.status == "archived" and reactivate:
                    status = "active"
                    archived_at = None
                    archive_reason = None
                else:
                    status = existing.status
                    archived_at = existing.archived_at
                    archive_reason = existing.archive_reason
                clean_tags = existing.tags if requested_tags is None else requested_tags
                clean_aliases = existing.aliases if requested_aliases is None else requested_aliases
                extra_frontmatter = existing.extra_frontmatter
                pre_write_sha = existing.sha256
            else:
                if expected_sha256 is not None:
                    raise VaultMemoryError(
                        ERR_CONFLICT,
                        f"Cannot update non-existent note {safe_id!r} with expected_sha256.",
                        {
                            "note_id": safe_id,
                            "expected_sha256": expected_sha256,
                            "current_sha256": None,
                        },
                    )

                clean_tags = requested_tags if requested_tags is not None else []
                clean_aliases = requested_aliases if requested_aliases is not None else []
                extra_frontmatter = {}
                pre_write_sha = None

                target_path = resolve_note_path(self.vault_root, note_type, safe_id)
                if target_path.exists() or target_path.is_symlink():
                    rel_target = target_path.relative_to(self.vault_root).as_posix()
                    raise VaultMemoryError(
                        ERR_CONFLICT,
                        f"Target note file {rel_target!r} already exists.",
                        {
                            "note_id": safe_id,
                            "path": rel_target,
                        },
                    )

                if not force_new:
                    self._check_duplicates(
                        title=title.strip(),
                        tags=clean_tags,
                        aliases=clean_aliases,
                    )

                ensure_vault_dirs(self.vault_root)
                action = "created"
                status = "active"
                archived_at = None
                archive_reason = None

            body_with_links = append_related_links(content, clean_links)
            updated_at = utc_now_iso()
            markdown_text = serialize_note(
                note_id=safe_id,
                note_type=note_type,
                title=title.strip(),
                status=status,
                tags=clean_tags,
                aliases=clean_aliases,
                updated_at=updated_at,
                body=body_with_links,
                archived_at=archived_at,
                archive_reason=archive_reason,
                extra_frontmatter=extra_frontmatter,
            )
            if pre_write_sha is None and (target_path.exists() or target_path.is_symlink()):
                rel_target = target_path.relative_to(self.vault_root).as_posix()
                raise VaultMemoryError(
                    ERR_CONFLICT,
                    f"Target note file {rel_target!r} already exists.",
                    {
                        "note_id": safe_id,
                        "path": rel_target,
                    },
                )
            if pre_write_sha is not None and target_path.is_file():
                current_disk_sha = compute_file_sha256(target_path)
                if current_disk_sha != pre_write_sha:
                    raise VaultMemoryError(
                        ERR_CONFLICT,
                        f"Note {safe_id!r} was modified concurrently on disk.",
                        {
                            "note_id": safe_id,
                            "expected_sha256": expected_sha256 or pre_write_sha,
                            "current_sha256": current_disk_sha,
                        },
                    )
            new_sha256 = atomic_write_text(target_path, markdown_text)
            record = load_note_file(self.vault_root, target_path)
            self.index.upsert_record(record)

        return {
            "action": action,
            "id": safe_id,
            "path": target_path.relative_to(self.vault_root).as_posix(),
            "sha256": new_sha256,
        }

    def _check_duplicates(
        self,
        *,
        title: str,
        tags: list[str],
        aliases: list[str],
    ) -> None:
        self.index.sync()
        dup_query = " ".join([title, *tags, *aliases]).strip()
        if not dup_query:
            return

        fts_hits = self.index.search(dup_query, status="active", limit=10, snippet_chars=240)
        scored_candidates: list[tuple[float, float, dict[str, Any]]] = []
        for hit in fts_hits:
            meta = self.index.get_note_meta(hit["id"])
            if meta is None:
                continue
            is_dup, sim = _compute_duplicate_similarity(
                input_title=title,
                input_tags=tags,
                input_aliases=aliases,
                cand_title=meta["title"],
                cand_tags=meta["tags"],
                cand_aliases=meta["aliases"],
            )
            if is_dup:
                scored_candidates.append(
                    (
                        sim,
                        hit["score"],
                        {
                            "id": hit["id"],
                            "title": hit["title"],
                            "score": hit["score"],
                            "snippet": hit["snippet"],
                        },
                    )
                )

        if scored_candidates:
            scored_candidates.sort(key=lambda item: (-item[0], -item[1], item[2]["id"]))
            top_3 = [item[2] for item in scored_candidates[:3]]
            raise VaultMemoryError(
                ERR_POTENTIAL_DUPLICATE,
                (
                    "Found active notes that closely match this title/tags/aliases. "
                    "Update an existing note or retry with force_new=True."
                ),
                {"candidates": top_3},
            )

    def archive(
        self,
        note_id: str,
        reason: str,
        *,
        expected_sha256: str | None = None,
    ) -> dict[str, Any]:
        """Mark an existing note as archived while preserving its Markdown file on disk."""
        safe_id = validate_note_id(note_id)
        if not isinstance(reason, str) or not reason.strip():
            raise VaultMemoryError(
                ERR_INVALID_INPUT,
                "Archive reason must be a non-empty string.",
                {"note_id": safe_id},
            )

        with note_lock(self.vault_root, safe_id):
            self.index.sync()
            self._raise_if_duplicate_id(safe_id)
            note_path = self._resolve_existing_note_path(safe_id, sync=False)
            if note_path is None:
                raise VaultMemoryError(
                    ERR_NOT_FOUND,
                    f"Note {safe_id!r} was not found.",
                    {"note_id": safe_id},
                )

            existing = load_note_file(self.vault_root, note_path)
            if expected_sha256 is not None and existing.sha256 != expected_sha256:
                raise VaultMemoryError(
                    ERR_CONFLICT,
                    f"SHA-256 mismatch when archiving note {safe_id!r}.",
                    {
                        "note_id": safe_id,
                        "expected_sha256": expected_sha256,
                        "current_sha256": existing.sha256,
                    },
                )

            archived_at = utc_now_iso()
            markdown_text = serialize_note(
                note_id=existing.id,
                note_type=existing.note_type,
                title=existing.title,
                status="archived",
                tags=existing.tags,
                aliases=existing.aliases,
                updated_at=archived_at,
                body=existing.body,
                archived_at=archived_at,
                archive_reason=reason.strip(),
                extra_frontmatter=existing.extra_frontmatter,
            )
            current_disk_sha = compute_file_sha256(note_path)
            if current_disk_sha != existing.sha256:
                raise VaultMemoryError(
                    ERR_CONFLICT,
                    f"Note {safe_id!r} was modified concurrently on disk.",
                    {
                        "note_id": safe_id,
                        "expected_sha256": expected_sha256 or existing.sha256,
                        "current_sha256": current_disk_sha,
                    },
                )
            new_sha256 = atomic_write_text(note_path, markdown_text)
            record = load_note_file(self.vault_root, note_path)
            self.index.upsert_record(record)

        return {
            "id": existing.id,
            "status": "archived",
            "archived_at": archived_at,
            "sha256": new_sha256,
        }

    def stats(self) -> dict[str, Any]:
        """Sync index and return vault/index statistics."""
        self.index.sync()
        stats = self.index.stats()
        stats["skipped_errors"] = list(self.index.last_sync_errors)
        return stats
