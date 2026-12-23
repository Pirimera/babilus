# Console

React successor to the [ops console](../ops-console/). It signs people in with their own [console account](../../docs/operations/runbook.md#console-accounts), sets up new accounts and shows gateway readiness. Keep using the ops console for administration.

The [image](Dockerfile) serves the built files with Nginx and forwards `/v1/admin`, `/v1/console` and `/ready` to the gateway's console listener. It holds no credentials. Follow [Console accounts](../../docs/operations/runbook.md#console-accounts) to run it.

Use Bun 1.5.0. From the repository root, run

```bash
bun install
bun run dev
bun run typecheck && bun run test && bun run build
```

The development server listens on `http://127.0.0.1:5173` and sends `/v1` and `/ready` to the gateway's console listener at `http://127.0.0.1:3082`. Set `CONSOLE_API` to use another address. The gateway needs `CONSOLE_ORIGIN=http://127.0.0.1:5173`, and `http://localhost:5173` counts as a different origin. The session cookie is `Secure`, so use a browser that accepts such cookies on loopback.

A setup link has the form `/#setup=TOKEN`. The page removes the token from the address bar and draws the QR code locally. The CSRF token stays in memory. A 401 from the session check returns the browser to the sign-in form within a minute.

Import UI parts from `@publikit/ui` and its public entry points. See [Publikit packages](../../packages/publikit/README.md) for updates and the later move to npm.
