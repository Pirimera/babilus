# 0005 · Give console administrators their own accounts

**Status**. Accepted. The gateway serves the console listener. The console application has sign-in and account setup screens. Its image is an optional release role.

## Context

The ops console adds one shared platform key to every request, so anyone who can reach it has full access. Audit records name a proxy identity or a client address instead of a person. The new [console](../../apps/console/README.md) must work without a cloud account or another application, including on offline sites.

The gateway port is not a private boundary. Consumers sync tenant policy through the [public tunnel](../../deploy/networking/cloudflared/config.yml.example), which leaves `/v1/admin` reachable there. A sign-in form on the same port would accept password guesses from the internet.

## Decision

Keep accounts, sessions and role checks in the Rust gateway and PostgreSQL. The [contract](../../contracts/openapi.yaml) lists 11 console operations. `x-required-role` gives the smallest role for each admin operation.

- **Separate listener.** Serve `/v1/console/*` and session access to `/v1/admin/*` on a second port, 3082 by default. Only the console proxy on the Compose network reaches it, and no host port is published. The public port keeps accepting the platform key and ignores cookies.
- **Network path.** Bind the console to loopback and publish it inside the tailnet with Tailscale Serve, which terminates HTTPS with a certificate for the device name. Never use Tailscale Funnel. The network limits who can reach the form. The session decides who the person is, so Tailscale headers grant nothing. An SSH port forward remains the recovery path. List the exact console origins in the gateway configuration, including the loopback address used by the port forward.
- **Sign-in.** Require a password and a TOTP code in one request. Hash passwords with Argon2id and bound the number of parallel hashes. Encrypt TOTP secrets with a dedicated key. Never reuse the job keyring.
- **Sessions.** Store a digest of a random token. End a session after 30 idle minutes or 12 hours. Read the user and role on every request, so a change applies at once. Close log streams when their session ends.
- **Browser protection.** Use a `__Host-` cookie with `Secure`, `HttpOnly` and `SameSite=Strict`. Also require a CSRF token on writes, because other ports on the same host count as the same site.
- **Roles.** `viewer` reads settings and status. `operator` also handles queues, maintenance, logs and playground calls. `admin` also reads and changes tenant policy and changes catalogs, models and users. Policy documents contain the digest of the tenant API key, so lower roles see only the tenant list. An admin operation without an assigned role fails the build.
- **Audit.** Record `user:<username>` from the session. Ignore identity headers on the console listener. Record sign-ins, refusals, user changes and resets without passwords, codes or tokens.
- **First account and recovery.** A server command prints a one-time setup token. It is also the way back in for the last administrator. There are no recovery codes.

## Consequences

- Applications that use the platform key need no change.
- The implementation adds a migration, a key to back up and an Argon2 dependency. The operation count in the runtime build changes from 71 to 82.
- A `Secure` cookie needs HTTPS or a loopback address. Tailscale Serve and the SSH port forward both fit. Plain HTTP on a Tailscale address will not support sign-in. Check loopback cookies in each supported browser before release.
- Tailscale certificates put the device name in public certificate logs. Choose a name that reveals nothing.
- The ops console proxy admits loopback and tailnet addresses only. A container sees neither when a request arrives through a published loopback port. The new console image must not copy that address list. It relies on the loopback binding and the session.
- Codes depend on the server clock. Offline sites need a working time source.
- The new console can run beside the ops console. The shared key leaves the console proxy only after the ops console is retired. Until then, access to the ops console still bypasses these roles.
- A rollback removes the listener. The platform key keeps working.

## Left for later

Passkeys, OIDC, tenant-scoped administrators and a second confirmation for sensitive actions. The user table must allow an external identity and a tenant scope without a rewrite.

## Validation

Test a missing, expired and revoked session, every role against every admin operation, a reused code, a wrong origin, a missing CSRF token and the last administrator. Verify that refused requests change nothing. Verify that the public port returns 404 for `/v1/console/*` and 401 for a cookie on `/v1/admin/*`. Run the checks on fresh and upgraded databases.
