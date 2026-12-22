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


def _create_dir_link(link_path: Path, target_dir: Path) -> None:
    """Create a directory symlink, falling back to an NTFS junction on unprivileged Windows."""
    try:
        link_path.symlink_to(target_dir, target_is_directory=True)
    except OSError:
        if os.name == "nt":
            import _winapi

            _winapi.CreateJunction(str(target_dir), str(link_path))
        else:
            raise


def test_iter_vault_note_files_recursive_and_ignores_hidden_dirs(tmp_path: Path) -> None:
    from vault_memory_mcp.vault import iter_vault_note_files

    expected_rel = [
        "decisions/2026/dec-nested.md",
        "logs/2026/12/log-nested.md",
        "preferences/style/pref-nested.md",
        "projects/team-a/backend/proj-nested.md",
        "projects/proj-root.md",
    ]
    for rel in expected_rel:
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("# note\n", encoding="utf-8")

    # Hidden folders at any depth must be ignored
    for hidden_rel in (
        "projects/.hidden/secret.md",
        "decisions/2026/.obsidian/plugin-note.md",
        "logs/.trash/deleted.md",
        "preferences/.git/internal.md",
    ):
        p = tmp_path / hidden_rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("# hidden\n", encoding="utf-8")

    # Notes outside the four typed folders are not indexed
    other = tmp_path / "inbox" / "untyped.md"
    other.parent.mkdir(parents=True, exist_ok=True)
    other.write_text("# inbox\n", encoding="utf-8")

    found_rel = [p.relative_to(tmp_path.resolve()).as_posix() for p in iter_vault_note_files(tmp_path)]
    assert found_rel == sorted(expected_rel)


def test_iter_vault_note_files_ignores_escaping_and_hidden_dir_links(tmp_path: Path) -> None:
    from vault_memory_mcp.vault import iter_vault_note_files

    vault = tmp_path / "vault"
    outside = tmp_path / "outside"
    (vault / "projects" / "sub").mkdir(parents=True)
    (vault / "projects" / ".secret").mkdir(parents=True)
    outside.mkdir(parents=True)

    real_note = vault / "projects" / "sub" / "proj-ok.md"
    real_note.write_text("# ok\n", encoding="utf-8")
    (vault / "projects" / ".secret" / "hidden.md").write_text("# hidden\n", encoding="utf-8")
    (outside / "escaped.md").write_text("# outside\n", encoding="utf-8")

    _create_dir_link(vault / "projects" / "escape_dir", outside)
    _create_dir_link(vault / "projects" / "hidden_dir_link", vault / "projects" / ".secret")
    # Cycle / duplicate in-vault link must not loop or duplicate real_note
    _create_dir_link(vault / "projects" / "sub" / "loop_to_root", vault / "projects")

    found_rel = [p.relative_to(vault.resolve()).as_posix() for p in iter_vault_note_files(vault)]
    assert found_rel == ["projects/sub/proj-ok.md"]


def test_iter_vault_note_files_ignores_escaping_file_symlink_branch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from vault_memory_mcp import vault as vault_mod

    vault = tmp_path / "vault"
    outside = tmp_path / "outside"
    (vault / "decisions").mkdir(parents=True)
    outside.mkdir(parents=True)

    good = vault / "decisions" / "dec-good.md"
    good.write_text("# good\n", encoding="utf-8")
    escaped_target = outside / "secret.md"
    escaped_target.write_text("# secret\n", encoding="utf-8")
    fake_link = vault / "decisions" / "dec-escape.md"
    fake_link.write_text("# placeholder\n", encoding="utf-8")

    real_is_reparse = vault_mod._is_reparse_or_symlink
    real_resolve = Path.resolve

    def fake_is_reparse(entry: os.DirEntry[str], st: os.stat_result) -> bool:
        if entry.name == "dec-escape.md":
            return True
        return real_is_reparse(entry, st)

    def fake_resolve(self: Path, strict: bool = False) -> Path:
        if self.name == "dec-escape.md":
            return real_resolve(escaped_target, strict=strict)
        return real_resolve(self, strict=strict)

    monkeypatch.setattr(vault_mod, "_is_reparse_or_symlink", fake_is_reparse)
    monkeypatch.setattr(Path, "resolve", fake_resolve)

    found_rel = [p.relative_to(vault.resolve()).as_posix() for p in vault_mod.iter_vault_note_files(vault)]
    assert found_rel == ["decisions/dec-good.md"]


def test_iter_vault_note_files_real_file_symlink_outside_vault(tmp_path: Path) -> None:
    from vault_memory_mcp.vault import iter_vault_note_files

    vault = tmp_path / "vault"
    outside = tmp_path / "outside"
    (vault / "decisions").mkdir(parents=True)
    outside.mkdir(parents=True)

    good = vault / "decisions" / "dec-good.md"
    good.write_text("# good\n", encoding="utf-8")
    secret = outside / "secret.md"
    secret.write_text("# secret\n", encoding="utf-8")
    link = vault / "decisions" / "dec-link.md"
    try:
        link.symlink_to(secret)
    except OSError:
        pytest.skip("OS does not permit creating file symlinks without elevated privileges")

    found_rel = [p.relative_to(vault.resolve()).as_posix() for p in iter_vault_note_files(vault)]
    assert found_rel == ["decisions/dec-good.md"]
