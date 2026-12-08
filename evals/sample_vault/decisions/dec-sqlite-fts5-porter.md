---
id: dec-sqlite-fts5-porter
type: decision
title: Incremental SQLite FTS5 Index with Porter Stemming
status: active
tags: [search, indexing, sqlite, fts5]
aliases: [sqlite-fts5-index, weighted-bm25-search]
updated_at: 2026-11-10T09:20:00Z
---
# Incremental SQLite FTS5 Index with Porter Stemming

## Decision
The full-text search indexing engine for Helios workspace knowledge notes MUST maintain an incremental SQLite FTS5 index (`porter unicode61 tokenchars '_'`) with weighted BM25 ranking across title, aliases, tags, and body.

## Context
Supersedes [[dec-regex-file-scan]], cutting median query latency from 260 ms to under 4 ms at 5,000+ Markdown notes while preserving bounded snippet extraction (`FTS5_SNIPPET_CHARS=240`).

## Related
- [[proj-knowledge-index]]
- [[dec-regex-file-scan]]
