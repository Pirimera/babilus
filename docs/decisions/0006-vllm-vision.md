# 0006 · Offer vLLM for vision

**Status**. Implemented in source. A site selects it in its deployment profile. Ollama stays the default.

## Context

Vision is the main GPU load of a site that analyzes photos. Until now one GPU lease covered one request, so photos were analyzed one after another. Ollama also reserved memory for its full context.

## Decision

Run the pinned Qwen3-VL 8B FP8 model on the official vLLM image as the internal `vllm-vlm` service. `vlm-service` keeps validating images and results and speaks to either engine. It sends inline bytes and never a URL.

Vision requests of one process may share a GPU lease up to `VISION_CONCURRENCY`. The PostgreSQL and Valkey fences do not change. Other groups and processes still wait for the whole device.

Text and embeddings stay on Ollama. The managed `vllm-llm` server needs an administrator to start a model after each restart, which does not suit an unattended default.

## Consequences

The weights are a separate verified download. Portable and offline sites cannot select vLLM vision, because their signed package does not contain the image or the weights. A photo is scaled to at most two megapixels before the model reads it.
