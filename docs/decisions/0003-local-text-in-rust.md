# 0003 · Call local text engines from the control plane

**Status**. Accepted. The direct transport exists but is off by default, and `llm-service` still serves local text. [0002](0002-python-inference.md) applies to it until the direct transport becomes the default.

## Context

`llm-service` runs no model. It translates a gateway request into an Ollama or vLLM call and returns the text. The Rust runtime already calls Ollama directly for embeddings, decodes OpenAI-compatible streams and removes reasoning blocks.

The extra process also weakens GPU admission. When a caller of the buffered `/infer` route disconnects, the worker continues its engine request. The gateway has released the GPU lease by then. A test with a synthetic engine showed generation still running six seconds after the caller left. The streaming route stopped at once.

## Decision

Move the Ollama and vLLM text adapters into `babilus-runtime`. The gateway and consumer call the engines over the internal network. Retire the `llm-service` image after one release in which both transports are available.

Engines, model files and model libraries stay in their own containers. Vision, OCR, face, speech, media and training stay in Python under 0002.

## Consequences

- Dropping a request closes the engine connection while the GPU lease is still held.
- One container, one network hop and one copy of the reasoning filter disappear. Expect no visible change in model latency.
- Engine selection moves to the gateway and consumer. Both must have the same settings.
- The release manifest, GPU qualification and synthetic test workers change.

## Validation

Follow the delivery steps in the [design](../architecture/local-text-engines.md) and settle its open questions before the steps that need them. Make the direct transport the default only after its acceptance criteria pass, including a rollback rehearsal. Reconsider if an engine needs a library inside the calling process.
