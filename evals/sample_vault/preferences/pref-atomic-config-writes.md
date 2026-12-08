---
id: pref-atomic-config-writes
type: preference
title: Atomic Temp-File Rename for Local State Files
status: active
tags: [storage, persistence, posix, reliability]
aliases: [atomic-file-writes, crash-safe-persistence]
updated_at: 2026-11-21T11:20:00Z
---
# Atomic Temp-File Rename for Local State Files

## Preference
Local state files, manifests, and index snapshots MUST never be mutated in place. Always serialize full UTF-8 bytes into a sibling temporary file in the target directory, call `flush()` plus `os.fsync()` (`OS_FSYNC_REQUIRED=true`), close the descriptor, and atomically swap via `os.replace()`.

## Rationale
In-place truncation risks `ERR_PARTIAL_WRITE` and torn configuration payloads whenever power loss or `SIGKILL` interrupts I/O mid-stream.

## Related
- [[proj-artifact-vault]]
- [[proj-knowledge-index]]
