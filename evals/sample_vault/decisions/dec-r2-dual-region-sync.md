---
id: dec-r2-dual-region-sync
type: decision
title: Dual-Region Replicated Object Storage with Lifecycle Tiering
status: active
tags: [storage, backup, replication, rpo]
aliases: [dual-region-object-store, active-cold-tiering]
updated_at: 2026-10-22T10:40:00Z
---
# Dual-Region Replicated Object Storage with Lifecycle Tiering

## Decision
Cold artifact object storage and backup buckets MUST replicate asynchronously across two geographic regions (`us-east` and `eu-west`) with automated 30-day lifecycle tiering and a 15-minute RPO (`BACKUP_RPO_MINUTES=15`).

## Context
Supersedes [[dec-single-region-s3-archive]], eliminating single-region outage exposure and reducing cross-AZ egress overhead for [[proj-artifact-vault]].

## Related
- [[proj-artifact-vault]]
- [[dec-single-region-s3-archive]]
