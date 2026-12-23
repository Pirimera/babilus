# 0003 · Use Valkey for queueing and coordination

**Status**. Implemented in source. An installation changes with its next store upgrade.

## Context

The previous image followed `redis:7-alpine`, which is Redis 7.4 under RSALv2 or SSPLv1. Babilus publishes this image for Apache-2.0 deployments. Valkey is a BSD-3-Clause fork of Redis 7.2 and serves every command Babilus uses.

## Decision

Build the store image from Valkey 8.1. The Compose service, image, volume and settings are called `valkey`, `babilus-valkey`, `valkey_data`, `VALKEY_IMAGE` and `VALKEY_URL`. The first Valkey releases kept the name `redis` for all of them.

Two things keep the old name on purpose. The URL scheme `redis://` and the client libraries name the protocol. The `redis` field in API responses is part of the public contract, so changing it needs a contract migration.

The gateway, consumer and database tools still read `REDIS_URL` when `VALKEY_URL` is absent. Release tools read an older manifest with `REDIS_IMAGE` only as an installed reference.

Stay on 8.1. It writes snapshot format 11, which Redis 7.4 can open after a rollback. Valkey 9 writes a format that Redis refuses.

## Consequences

Valkey refuses snapshots from Redis 7.4 (format 12). The [image entrypoint](../../deploy/images/valkey/open-snapshot.sh) converts such a file once, checks it with `valkey-check-rdb` and keeps the original. It stops without changes if the check fails. Follow the [store upgrade procedure](../operations/runbook.md#from-redis-74-to-valkey-81). Move to a later line only when a rollback to a Redis release is no longer needed.
