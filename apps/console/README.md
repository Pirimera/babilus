# Console

React successor to the [ops console](../ops-console/). It currently shows gateway readiness only. It has no sign-in and is not part of any release image. Keep using the ops console for administration.

Use Bun 1.5.0. From the repository root, run

```bash
bun install
bun run dev
bun run typecheck && bun run test && bun run build
```

The development server listens on loopback and sends `/api` to an ops console at `http://127.0.0.1:3090`. Set `CONSOLE_API` to use another address. The ops console adds the admin key to these requests, so do not expose the development server.

Import UI parts from `@publikit/ui` and its public entry points. See [Publikit packages](../../packages/publikit/README.md) for updates and the later move to npm.
