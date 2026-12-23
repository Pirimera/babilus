# Publikit packages

The [console](../../apps/console/README.md) uses `@publikit/ui`, which needs `@publikit/hooks` and `@publikit/utils`. They are not on npm yet, so this directory holds unmodified source copies under the MIT License. Bun links them as workspace packages.

Make changes upstream. CI compares every file with [UPSTREAM.sha256](UPSTREAM.sha256), which also records the upstream commit. To update the copy, run

```bash
python3 tools/dev/sync-publikit.py --from /path/to/source/checkout
bun install
python3 tools/dev/sync-publikit.py --check
```

The command reads committed files only and stops if this copy has local changes.

## Switch to npm

Console code imports package names and public entry points only. A console test enforces this. After the three packages are published:

1. Replace `workspace:*` with the published version of `@publikit/ui` in `apps/console/package.json`.
2. Remove this directory, its workspace entry in the root `package.json`, the sync command and its test.
3. Remove the Publikit steps from the CI console job and the scope, inventory, `.gitattributes` and `NOTICE` entries.
4. Run `bun install`, then the console checks.

No source file in the console needs to change.
