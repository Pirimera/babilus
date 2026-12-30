---
name: security-audit
description: Review a defined surface for access control, sensitive data exposure and trust-boundary failures during a defensive security assessment.
---

# Security audit

Establish the authorized scope, protected assets and expected access for each actor. Use the project's security policy and documented checks. Keep evidence redacted and use controlled test fixtures for verification.

1. Trace sensitive operations from each entry point to the enforcing boundary. Include background jobs and alternate access paths where relevant.
2. Check how identity is established, which claims are trusted, and where resource ownership and privileges are enforced. Verify denial for an unauthorized actor and correct access for an authorized one. UI visibility alone provides no enforcement.
3. Follow sensitive data through storage, client responses, caches, logs and errors. Check that secrets stay within their intended trust boundary.
4. Inspect input handling at interpreters and rendering boundaries, default privileges and failure paths. Validate flagged patterns in context before reporting a defect.
5. Distinguish verified findings from untested assumptions. Document limits on available evidence and coverage.

Rank findings by impact and reachability using the project's severity scale when available. For each include location, affected actor or data, evidence, remediation and a regression check. Omit raw credentials and personal data.
