---
name: review-changes
description: Review a proposed change, diff or pull request for concrete defects, regressions and missing verification. Use for a change-focused code review.
---

# Review changes

Establish the requested base and head or the intended working changes. Follow the repository's review criteria. Keep the review read-only unless fixes were requested.

1. Read the diff and enough unchanged context to reconstruct the previous contract. Check callers, tests and generated or persisted interfaces that rely on it.
2. Trace changed branches with a specific input or sequence. Consider failure paths, authorization, concurrent updates and compatibility where the change touches them. For UI changes include keyboard access, localization and costly rendering.
3. Validate suspected regressions with a focused check or a concrete execution path. Separate pre-existing issues from failures introduced or exposed by this change.
4. Check which project quality gates actually ran. Describe any untested behavior and its risk. Avoid claiming success from an absent check.

## Findings

Lead with actionable findings in severity order. Give the changed file and line, triggering condition, consequence and smallest useful correction. Use the project's scale when available. Otherwise use Critical for security or data loss, Major for broken behavior, Minor for limited impact and Comment for optional feedback.

End with a merge recommendation and verification gaps. If no actionable issue is supported, say so explicitly.
