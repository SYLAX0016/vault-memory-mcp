---
id: proj-artifact-vault
type: project
title: Helios Artifact Vault and Snapshot Store
status: active
tags: [artifacts, storage, checksums, backups]
aliases: [artifact-vault, snapshot-store]
updated_at: 2026-11-19T13:10:00Z
---
# Helios Artifact Vault and Snapshot Store

## Overview
`proj-artifact-vault` manages immutable build tarballs, container layer caches, and database snapshots persisted on [[dec-r2-dual-region-sync]].

## Integrity Verification
- `SNAPSHOT_SHA256_VERIFY=true`: requires full streaming SHA-256 verification before promoting any uploaded snapshot manifest.
- `ERR_CHUNK_CHECKSUM`: emitted when a multipart chunk digest differs from the client-declared manifest hash.

## Related
- [[dec-r2-dual-region-sync]]
- [[pref-atomic-config-writes]]
