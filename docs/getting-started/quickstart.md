# Run Babilus locally

Use a disposable database and a separate development environment. Follow the [local setup procedure](../../.agents/skills/local-dev/SKILL.md) for Linux or WSL, including prerequisites, key handling and startup commands.

1. Start PostgreSQL and Valkey. Keep the admin endpoint private.
2. Start the [Rust gateway and consumer](../../README.md#quick-start-local-dev). Check `curl -fsS http://127.0.0.1:3080/health`.
3. Start the job consumer for queued operations. Use a mock worker and synthetic inputs for tests without a GPU.
4. Inspect the [HTTP contract](../../contracts/openapi.yaml) for authentication and request formats.

Health confirms that the gateway responds. Test a complete request before relying on provider connectivity. Mock responses cannot establish model quality. For a persistent host, follow the [deployment guide](../deployment/README.md).
