"""Unit tests for vault_memory_mcp.vault and vault_memory_mcp.errors."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

import pytest

from vault_memory_mcp.errors import (
    ERR_INVALID_INPUT,
    ERR_INVALID_PATH,
    ERR_NOT_FOUND,
    VaultMemoryError,
)
from vault_memory_mcp.vault import (
    append_related_links,
    atomic_write_text,
    compute_file_sha256,
    extract_wikilinks,
    load_note_file,
    normalize_newlines,
    parse_note_markdown,
    resolve_note_path,
    serialize_note,
    validate_note_id,
    validate_note_type,
)


def test_error_to_dict() -> None:
    err = VaultMemoryError(ERR_INVALID_PATH, "bad path", {"note_id": "../x"})
    assert err.to_dict() == {
        "error": {
            "code": ERR_INVALID_PATH,
            "message": "bad path",
            "details": {"note_id": "../x"},
        }
    }


def test_validate_note_type() -> None:
    assert validate_note_type("project") == "projects"
    assert validate_note_type("decision") == "decisions"
    assert validate_note_type("preference") == "preferences"
    assert validate_note_type("log") == "logs"
    with pytest.raises(VaultMemoryError) as exc_info:
        validate_note_type("unknown")
    assert exc_info.value.code == ERR_INVALID_INPUT


@pytest.mark.parametrize(
    "bad_id",
    [
        "../secret",
        "sub/note",
        "sub\\note",
        "C:note",
        "bad\x00id",
        "..",
    ],
)
def test_validate_note_id_rejects_path_traversal(bad_id: str, tmp_path: Path) -> None:
    with pytest.raises(VaultMemoryError) as exc_info:
        validate_note_id(bad_id)
    assert exc_info.value.code == ERR_INVALID_PATH

    with pytest.raises(VaultMemoryError) as exc_info2:
        resolve_note_path(tmp_path, "decision", bad_id)
    assert exc_info2.value.code == ERR_INVALID_PATH


@pytest.mark.parametrize(
    "bad_id",
    [
        "",
        "Uppercase",
        "has space",
        "-leading-dash",
        "_leading_underscore",
        "a" * 129,
    ],
)
def test_validate_note_id_rejects_regex_mismatch(bad_id: str) -> None:
    with pytest.raises(VaultMemoryError) as exc_info:
        validate_note_id(bad_id)
    assert exc_info.value.code == ERR_INVALID_INPUT


def test_atomic_write_normalizes_crlf_and_matches_sha256(tmp_path: Path) -> None:
    target = resolve_note_path(tmp_path, "decision", "dec-01_test")
    raw = serialize_note(
        note_id="dec-01_test",
        note_type="decision",
        title="Use UTF-8 and LF",
        status="active",
        tags=["storage", "unicode-ü"],
        aliases=["utf8-lf"],
        updated_at="2026-12-01T10:00:00Z",
        body="Line one\r\nLine two\rLine three",
    )
    sha = atomic_write_text(target, raw.replace("\n", "\r\n"))
    disk_bytes = target.read_bytes()
    assert b"\r" not in disk_bytes
    assert sha == hashlib.sha256(disk_bytes).hexdigest()
    assert sha == compute_file_sha256(target)


def test_atomic_write_cleans_temp_file_on_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = resolve_note_path(tmp_path, "log", "log-fail")
    atomic_write_text(target, "original\n")

    def boom(src: str | os.PathLike[str], dst: str | os.PathLike[str]) -> None:
        raise OSError("simulated replace failure")

    monkeypatch.setattr(os, "replace", boom)
    with pytest.raises(OSError):
        atomic_write_text(target, "new content\n")

    leftover_tmps = [p for p in target.parent.iterdir() if p.suffix == ".tmp"]
    assert leftover_tmps == []
    assert target.read_text(encoding="utf-8") == "original\n"


def test_parse_handles_unquoted_yaml_timestamp(tmp_path: Path) -> None:
    note_path = resolve_note_path(tmp_path, "decision", "dec-yaml-dt")
    note_path.parent.mkdir(parents=True, exist_ok=True)
    # PyYAML safe_load parses unquoted ISO-8601 dates as datetime objects.
    note_path.write_text(
        normalize_newlines(
            "---\n"
            "id: dec-yaml-dt\n"
            "type: decision\n"
            "title: Unquoted Timestamp\n"
            "status: active\n"
            "tags: [yaml]\n"
            "aliases: []\n"
            "updated_at: 2026-12-01T10:00:00Z\n"
            "---\n\n"
            "Body text with [[dec-other|Other Decision]] and [[proj-core]].\n"
        ),
        encoding="utf-8",
    )
    record = load_note_file(tmp_path, note_path)
    assert record.updated_at == "2026-12-01T10:00:00Z"
    assert record.outgoing_links == ["dec-other", "proj-core"]


def test_parse_archived_requires_archived_fields() -> None:
    bad_archived = (
        "---\n"
        "id: dec-old\n"
        "type: decision\n"
        "title: Old\n"
        "status: archived\n"
        "tags: []\n"
        "aliases: []\n"
        "updated_at: 2026-12-01T10:00:00Z\n"
        "---\n\nBody\n"
    )
    with pytest.raises(VaultMemoryError) as exc_info:
        parse_note_markdown(bad_archived)
    assert exc_info.value.code == ERR_INVALID_INPUT


def test_load_missing_file_raises_not_found(tmp_path: Path) -> None:
    missing = resolve_note_path(tmp_path, "project", "proj-missing")
    with pytest.raises(VaultMemoryError) as exc_info:
        load_note_file(tmp_path, missing)
    assert exc_info.value.code == ERR_NOT_FOUND


def test_wikilinks_extraction_and_append_related() -> None:
    text = "See [[dec-one|First]] and [[proj-two]] and [[dec-one]]."
    assert extract_wikilinks(text) == ["dec-one", "proj-two"]

    updated = append_related_links(text, ["dec-one", "pref-style", "pref-style", "dec-three"])
    assert "## Related" in updated
    assert "- [[pref-style]]" in updated
    assert "- [[dec-three]]" in updated
    assert updated.count("dec-one") == 2

    updated_again = append_related_links(updated, ["dec-four"])
    assert updated_again.count("## Related") == 1
    assert "- [[dec-four]]" in updated_again
