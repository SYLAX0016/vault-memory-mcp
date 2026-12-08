---
id: proj-knowledge-index
type: project
title: Helios Workspace Knowledge Indexer
status: active
tags: [search, fts5, markdown, indexing]
aliases: [knowledge-indexer, workspace-search]
updated_at: 2026-11-28T15:00:00Z
---
# Helios Workspace Knowledge Indexer

## Overview
`proj-knowledge-index` watches workspace Markdown directories and incrementally updates the SQLite FTS5 catalog specified in [[dec-sqlite-fts5-porter]].

## Indexing Parameters
- `FTS5_TOKENIZER_PORTER=true`
- `INDEX_DEBOUNCE_MS=150`: coalesces rapid editor saves before re-hashing modified files.
- `ERR_STALE_ETAG`: returned on optimistic concurrency mismatch when a caller supplies an outdated SHA-256 digest.

## Related
- [[dec-sqlite-fts5-porter]]
- [[pref-atomic-config-writes]]
