# Network review for a Babilus installation

Record the site identifier, owner, actual addresses, maintenance window and recovery contact in the operator's private change request. Share the following requirements with the network administrator.

- Keep PostgreSQL, Valkey and inference workers internal. Limit admin access to the approved private network. Publish only approved application routes through the site's TLS proxy.
- Select the [deployment profile](../../deploy/profiles/README.md) and list the exact model endpoints, callback destinations and download sources required by that profile. For a restricted network use [offline packages](../deployment/offline.md).
- Verify DNS and TLS validation, time synchronization, independent recovery access and denied routes. Document the existing rules and an explicit rollback for each approved change.

Use the [device checklist](device-security.md) for the host review.
