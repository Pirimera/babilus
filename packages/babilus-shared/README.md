# babilus-shared

The gateway, workers and training use this internal Python package. Shared modules import each other with relative imports. Keep service code and deployment data out of the package.

| Extra | Use |
| --- | --- |
| `config` | Load YAML, model bundles and prompt catalogs. Pass the caller’s `anchor` or a config directory. |
| `web` | Create FastAPI apps, handle ASGI disconnects and bound subprocess requests. |
| `media` | Validate URLs, download media and decode images. Combine with `web` for `image_inference` and `ffmpeg_frames`. |

Declare the extras in the consumer’s `pyproject.toml` and import from `babilus_shared`. The [root manifest](../../pyproject.toml) resolves the local package. Each process has a single YAML cache. Call `babilus_shared.config_loader.clear_config_yaml_cache()` after changing files in that process.

## Verify a change

Run the [environment sync](../../tools/README.md#locked-python-environments) again for every affected service. Each environment contains a wheel built from these sources. Restart running processes after syncing. The isolated installation test checks the imported location, Python files and `py.typed` marker.

```bash
python3 tools/dev/sync-python.py workers/llm --dev
python3 tools/dev/sync-python.py workers/llm --check-wheel
(cd workers/llm && .venv/bin/python -m pytest -q)
```

Each worker runs the [same HTTP contract](../../workers/tests/test_contract.py) alongside its own tests. Run the command in the selected worker directory so that `src.main` belongs to that service.
