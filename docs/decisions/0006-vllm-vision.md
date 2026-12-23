# 0006 · Offer vLLM for vision

**Status**. Implemented in source. A site selects it in its deployment profile. Ollama stays the default.

## Context

Vision is the main GPU load of a site that analyzes photos. Until now one GPU lease covered one request, so photos were analyzed one after another. Ollama also reserved memory for its full context.

## Decision

Run the pinned Qwen3-VL 8B FP8 model on the official vLLM image as the internal `vllm-vlm` service. `vlm-service` keeps validating images and results and speaks to either engine. It sends inline bytes and never a URL.

Vision requests of one process may share a GPU lease up to `VISION_CONCURRENCY`. The PostgreSQL and Valkey fences do not change. Other groups and processes still wait for the whole device.

Text and embeddings stay on Ollama. The managed `vllm-llm` server needs an administrator to start a model after each restart, which does not suit an unattended default.

## Consequences

On a DGX Spark with no other load, the site's prompts and photos of ordinary size gave 7 answers a minute with Ollama (Q4) and 6 with vLLM (FP8) one at a time. With four at once vLLM gave 15. The samples were short, with 2 to 9 answers each, so treat the numbers as an estimate. A single answer is not faster. The gain is throughput and memory: 17 GB instead of 45 GB.

The weights are a separate verified download. Portable and offline sites cannot select vLLM vision, because their signed package does not contain the image or the weights. A photo is scaled to at most two megapixels before the model reads it.
