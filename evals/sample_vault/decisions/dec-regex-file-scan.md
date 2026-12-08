---
id: dec-regex-file-scan
type: decision
title: On-Demand Regex Scan Over Raw Markdown Files
status: archived
tags: [search, indexing, fts, markdown]
aliases: [regex-scan-search, unindexed-grep]
updated_at: 2026-02-22T14:00:00Z
archived_at: 2026-11-10T09:20:00Z
archive_reason: Superseded by [[dec-sqlite-fts5-porter]] because linear file scans exceeded 250ms at 5000 knowledge notes.
---
# On-Demand Regex Scan Over Raw Markdown Files

## Legacy Decision
The full-text search indexing engine for knowledge notes executes a direct regex scan across all Markdown files on every query without maintaining a persistent index.

## Why Archived
Unindexed full-text search over knowledge notes scaled linearly with vault size and lacked stemming, ranking, or stale-status filtering. Replaced by [[dec-sqlite-fts5-porter]].
