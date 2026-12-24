# Design: local text engines in the control plane

**Accepted. Steps 1 to 3 are implemented, and `llm-service` remains the default.** This design supports decision [0003](../decisions/0003-local-text-in-rust.md). Default requests go through [llm-service](../../workers/llm/).

## Scope

| | Path |
| --- | --- |
| Today | gateway or consumer → `llm-service` → Ollama or vLLM |
| Direct | gateway or consumer → Ollama or vLLM |

The public API, tenant policy, routing order, circuit breaker, usage records and catalogs stay the same. Vision keeps its worker. New engines, new models and changes to sampling are out of scope.

## Components

One module, [local.rs](../../packages/babilus-runtime/src/local.rs), has an adapter for each engine. Three callers use it:

| Caller | Today |
| --- | --- |
| Text tasks and queued enrichment | `text.rs`, `infer` |
| Chat, buffered and streamed | `inference.rs`, `attempt` |
| Deployment probe | `runtime.rs`, `probe` |

The module takes the model ID, the registered Ollama name, prompt, messages, token limit, temperature, JSON mode and deadline. It returns either a complete result or the existing `cloud::stream::Event` stream. The caller keeps ownership of the GPU permit, as it does now.

- **Ollama.** `POST /api/generate`. Read newline-delimited JSON for streams.
- **vLLM.** `POST /v1/chat/completions`. Reuse the bounded SSE decoder in `cloud/stream.rs`. Its 4 MiB limit for operator endpoints is too small for long local answers because each token has its own frame. Make the limit a parameter and use 24 MiB, the current limit for buffered worker replies.

Keep `llm-service` as the logical name in `providers/registry.yaml`, `models/gpu.yaml` and the GPU groups. Installed sites own these files, so the move must not require a catalog migration. The name then identifies the local text lane, not a container.

## Engine selection

Preserve the rules introduced in `d63ade5`:

| Condition | Engine | When unavailable |
| --- | --- | --- |
| Model ID starts with `vllm:` | vLLM, prefix removed | Attempt fails |
| `LLM_ENGINE=vllm` | vLLM | Attempt fails |
| `LLM_ENGINE=auto` | vLLM if `/v1/models` lists the exact ID, otherwise Ollama | Ollama |
| `LLM_ENGINE=ollama` or unset | Ollama | Attempt fails |

A failed attempt lets the gateway try the next authorized route. It never selects another engine. The `auto` lookup runs under the GPU permit, takes at most five seconds and counts against the request deadline. An unknown `LLM_ENGINE` value stops startup. The worker currently treats it as `auto`.

## Behavior to preserve

- Send `ollama_model` from the registry to Ollama, or the model ID if there is none. Send the model ID to vLLM.
- For Ollama, join the trimmed messages with a blank line. Without messages use the prompt. Send `think: false` and `num_predict`.
- For vLLM, send the messages, `max_tokens`, `temperature` and `enable_thinking: false`. Request usage in streams.
- A [thinking target](../../config/README.md#the-same-model-with-thinking) of an evaluation is the only exception. The gateway sets `thinking` outside the client options, and the engine receives `think: true` or `enable_thinking: true`. The reply must contain a reasoning field or a closing `</think>`. Only the text after it leaves the module. A reply that ends with `length` is a failure. vLLM receives no `response_format` here.
- Default to 1024 tokens and temperature 0.7. Chat sends its own limit of 4096.
- In JSON mode send `format: json` to Ollama and `response_format` to vLLM. A `document_findings` pack adds its reply schema outside the client options. Ollama then receives that schema as `format`. vLLM still receives `json_object`.
- Accept `stop` and `length` as stream endings. Reject error frames, a different model, invalid UTF-8, lines over 1 MiB and streams without an end marker. Ollama may add `:latest` to the name.
- Return static errors only. Engine error text can repeat the prompt.

Ollama currently ignores the client's temperature. Preserve that here and decide on it separately, so that a transport change does not alter answers.

## Traps

1. **Empty answers.** The worker removes reasoning before the gateway checks for an empty answer. Once the worker is gone, check the *filtered* text. Otherwise an answer containing only reasoning becomes a successful empty reply and suppresses fallback.
2. **Filtering twice.** Buffered text now passes the filter in the worker and again in the gateway. The results can differ if removing one block forms a new tag. For example, `<thi<think>x</think>nk>secret` becomes `<think>secret` after one pass and empty after two. Repeat the buffered filter until the text stops changing, with a small limit. Reject the answer at the limit. Streams already use a single pass. Buffered chat currently returns an empty successful answer for this example and charges it. With trap 1 fixed, it fails and permits fallback.
3. **Cache identity.** The result cache key contains the worker address. Replace it with the engine mode and both engine origins. Existing entries then miss once and expire within seven days.
4. **Cancelling twice.** At a stream deadline the worker times out just as the gateway disconnects. The second cancellation can interrupt the first cleanup and leave the engine generating. In a synthetic test with disconnects within two milliseconds of the deadline, about one request in ten stayed open. The worker now cancels its engine request once and waits for the cleanup. The direct transport has a single owner that closes the connection on drop.
5. **Deployment probe.** The probe names no model and relies on `OLLAMA_MODEL` in the worker. Resolve the text model of the device profile through the registry instead. Continue to require Ollama for the default release.

## Configuration

| Setting | Change |
| --- | --- |
| `LLM_ENGINE` | Read by gateway and consumer. The release check requires equal values. |
| `OLLAMA_URL` | Compose passes the same value to both roles. The worker keeps its fixed address. In direct mode, a site with an override moves its text requests to that server. The offline profile rejects this. |
| `VLLM_SERVER_URL` | The only vLLM address, for the managed server and for text. The worker derives its address from it. |
| `VLLM_LLM_URL` | Former worker setting, removed with the worker. The release check and direct startup reject a different server. |
| `OLLAMA_TIMEOUT`, `VLLM_TIMEOUT` | Not used for text. The request deadline applies. Vision keeps `OLLAMA_TIMEOUT`. |
| `OLLAMA_MODEL` | Not used for text. Vision still accepts it as a last resort. |
| `LOCAL_TEXT_TRANSPORT` | Temporary. `worker` or `direct`. Removed with the worker. |

CPU profiles never contact a local engine. Keep the existing checks ahead of the new module.

## Security

The gateway and consumer already share the internal network with both engines, so no new network access is needed. Use the shared HTTP client without proxies, redirects or cookies. Treat every engine reply as untrusted input. Keep Ollama and vLLM off public interfaces.

The worker process currently separates engine replies from the credentials held by the control plane. The direct path removes that layer. Size limits, strict decoding and memory-safe parsing replace it.

## Health and logs

Keep `workers.llm` in the admin health response, so the console and API clients do not change. In direct mode it reports whether the selected engine responds: `/api/version` for Ollama and `/v1/models` for vLLM. In `auto` mode Ollama decides because it is the fallback. Update the OpenAPI description first. Remove `llm-service` from the log allowlist only when the container is retired.

## Delivery

Each step is a separate change and leaves the system releasable.

1. **Test engines (done).** [Synthetic servers](../../tests/fixtures/engines.py) and a [recording](../../tests/fixtures/local_text.json) of the current worker's requests and results, checked by [check_local_text.py](../../tests/parity/check_local_text.py).
2. **Direct transport (done).** The module and `LOCAL_TEXT_TRANSPORT`, with `worker` as the default. The local engine, GPU and service suites run with both values. The other text and chat suites speak the worker protocol and keep the default.
3. **Release checks (done).** Compose passes the engine settings to both roles. [release.py](../../tools/lib/release.py) compares them. The [runbook](../operations/runbook.md#local-text-transport) covers the switch and its rollback.
4. **Change the default.** Release with `direct`. Keep the worker image in the manifest and the container running.
5. **Retire the worker.** In the following release remove `workers/llm`, its image, `LLM_IMAGE`, the temporary switch and unused parts of `babilus-shared`. Update the default and portable release plans.

GPU qualification currently runs `gpu_probe.py` inside the worker container. Replace it before step 5.

## Rollback

During step 4 set `LOCAL_TEXT_TRANSPORT=worker` and recreate the gateway and consumer. No image or database change is needed. After step 5 use the previous signed release with its own manifest, which still contains the worker. The design adds no database migration or change to queued jobs.

## Acceptance criteria

- Both transports produce the same engine requests, answers, usage, attempts and errors for every synthetic case. The documented exceptions are the `LLM_ENGINE` check, cancellation and buffered answers left empty by the second filter pass.
- Cases cover each engine rule, both reply types, JSON mode, reasoning-only answers, split UTF-8, oversized replies, wrong models, missing end markers, timeouts and fallback.
- When a buffered or streamed caller disconnects, or a GPU lease is lost, the engine connection closes within one second. No other request receives the GPU earlier.
- `tests/verify.sh` passes on fresh and upgraded databases.
- Real Ollama and vLLM servers pass the deployment probe, a streamed chat and a cancelled request. Record this separately from the synthetic results.
- An operator rehearses the rollback on an isolated installation.

## Decided

There is one vLLM address, `VLLM_SERVER_URL`. Register a second server as a separate provider so that routing, policy and usage records can see it.

## Open questions

| Question | Recommendation |
| --- | --- |
| What runs GPU qualification without the worker? | A small Rust probe in the gateway image that uses the same module. It needs no database and tests the shipped adapter. |
| How long do both transports stay? | One release |
