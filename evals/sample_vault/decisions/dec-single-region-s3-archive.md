---
id: dec-single-region-s3-archive
type: decision
title: Single-Region S3 Bucket for Cold Artifact Storage
status: archived
tags: [storage, backup, replication, artifacts]
aliases: [single-region-s3, legacy-cold-bucket]
updated_at: 2026-01-19T15:00:00Z
archived_at: 2026-10-22T10:40:00Z
archive_reason: Superseded by [[dec-r2-dual-region-sync]] to eliminate cross-AZ egress fees and satisfy multi-region backup replication RPO.
---
# Single-Region S3 Bucket for Cold Artifact Storage

## Legacy Decision
Cold artifact object storage replication and backup bucket layout relies on a single `us-east-1` S3 bucket without cross-region replication.

## Why Archived
A single backup bucket without cross-region object storage replication violated enterprise DR requirements and incurred high egress charges for EU builds. Replaced by [[dec-r2-dual-region-sync]].
