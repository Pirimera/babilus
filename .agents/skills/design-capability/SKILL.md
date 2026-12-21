---
name: design-capability
description: Design or review a reusable Babilus capability, department example, evaluation set or package proposal. Distinguish product design from runtime support.
---

# Design a capability

Use the [catalog](../../../docs/capabilities/README.md), [package proposal](../../../docs/capabilities/PACK.md) and [Roadmap](../../../docs/roadmap/README.md). Check the current [contract](../../../contracts/openapi.yaml) before describing an operation as available. Keep proposals in [docs/capabilities/](../../../docs/capabilities/). For self-contained experimental data packs, follow the [examples](../../../capabilities/README.md) and [offline checks](../../../examples/quickstart/README.md). Do not register them with a provider or imply runtime support.

1. Define one repeatable task, its accountable reviewer, required source material, permitted output and cost of an incorrect result. Look for an existing reusable task before introducing another one. Keep department vocabulary in the package.
2. Record ID, version, locale, input and output schemas, source references and review conditions. Use data-only assets with local references. Exclude executable hooks, secrets, model pins, remote schemas, tool grants and callback destinations.
3. Check the intersection of package requirements and tenant permissions. A package can restrict access further. It cannot grant access. Exclude unauthorized content before inference. Separate a draft from approval and execution.
4. Provide synthetic cases covering normal evidence, missing or contradictory evidence, a wrong source version and instructions embedded in source text. Keep expected answers out of model input. Include a denied case with zero external calls. Define critical failures, abstention and human review explicitly.
5. For comparisons, keep inputs and scoring constant. Record model and package versions, language, execution profile, quality, latency, usage and reviewer decision. Mark missing measurements as unknown. Report simulated behavior separately from model quality.

For example, a legal clause summary can cite a section and flag an ambiguity. It cannot accept a contract. For implementation, use the [API workflow](../add-api-endpoint/SKILL.md) and provide tests for policy denial and backward compatibility.
