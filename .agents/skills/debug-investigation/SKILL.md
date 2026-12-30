---
name: debug-investigation
description: Investigate a failure, regression or unexpected result by reproducing it and tracing the first incorrect state.
---

# Debug investigation

1. Pin down expected and observed results for the same input, version, configuration and identity. Use a minimal safe reproduction or explain what evidence is missing.
2. Compare with a working case. Trace the value across boundaries until you can identify the last correct state and the first incorrect one. For intermittent failures record event order and shared state.
3. Choose a check that distinguishes competing explanations. Change one variable at a time. Use the project's documented diagnostics, verifying the target and access before querying a remote system. Redact sensitive data.
4. Connect the cause to the symptom. If evidence is incomplete, give the leading hypothesis and the next discriminating check. Identify any mitigation that leaves the cause in place.
5. When a fix is requested, correct the responsible boundary. Run the original reproduction and a nearby unaffected case. Where feasible, show a regression test failing before and passing after.

Report the cause, supporting evidence, recommended or applied fix, verification and remaining uncertainty. Separate failed checks from checks you could not run.
