---
id: proj-identity-core
type: project
title: Helios Identity and Tenant IAM Core
status: active
tags: [iam, auth, jwt, scim]
aliases: [identity-iam, tenant-auth-service]
updated_at: 2026-11-18T11:45:00Z
---
# Helios Identity and Tenant IAM Core

## Overview
`proj-identity-core` issues Ed25519 access tokens under [[dec-short-lived-jwt-ed25519]] and synchronizes enterprise directory memberships via SCIM v2.

## Security Controls
- `JWKS_ROTATION_DAYS=30`: automated signing key rollover with 48-hour dual-publish overlap.
- `ERR_TENANT_SUSPENDED`: returned during token exchange when a workspace fails billing compliance.
- `SCIM_SYNC_CRON="0 */2 * * *"`

## Related
- [[dec-short-lived-jwt-ed25519]]
- [[pref-structured-json-logs]]
