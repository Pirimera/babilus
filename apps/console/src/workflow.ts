import {
  ApiError, BRIEF, PROOFREAD, previewPack, runBrief, runProofread,
  type Brief, type Evaluation, type PlaygroundResult, type Preview, type Source,
} from "./api";
import { points, segments } from "./findings";

export const DRAFT_VERSION = "0.1.0";
export const CHECK_VERSION = "0.2.0";
export const WORKFLOW_PERMISSIONS = [
  `capability.${BRIEF}@${DRAFT_VERSION}`,
  `capability.${PROOFREAD}@${CHECK_VERSION}`,
];
export const SOURCE_LIMIT = 4096;
export const MAX_SOURCES = 8;
export type Target = Preview["targets"][number];

function invalid(): never {
  throw new ApiError(502, "INVALID_HANDOFF", "The response did not match this step.");
}

async function approved(pack: typeof BRIEF | typeof PROOFREAD, version: string, signal: AbortSignal) {
  const plan = await previewPack(pack, version, signal);
  if (
    plan.capability_id !== pack || plan.version !== version ||
    plan.execution !== "local" || plan.external_allowed !== false
  ) invalid();
  return plan.targets.filter((target) => target.allowed === true);
}

function same(a: Target, b: Target) {
  return a.model === b.model && a.thinking?.model === b.thinking?.model &&
    a.thinking?.max_tokens === b.thinking?.max_tokens && a.thinking?.max_seconds === b.thinking?.max_seconds;
}

/** A preview only helps select a target. The gateway authorizes each POST separately. */
export async function workflowTargets(signal: AbortSignal) {
  const [draft, check] = await Promise.all([
    approved(BRIEF, DRAFT_VERSION, signal),
    approved(PROOFREAD, CHECK_VERSION, signal),
  ]);
  return draft.filter((a) => check.some((b) => same(a, b)));
}

function accepted<T>(answer: PlaygroundResult<T>, pack: string, version: string) {
  const { result } = answer;
  if (
    result?.capability_id !== pack || result.version !== version || result.locale !== "tr" ||
    result.review_status !== "required" || result.decision?.execution !== "local" ||
    result.decision.external_actions !== false || typeof result.run_id !== "string" ||
    !/^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i.test(result.run_id) || !result.output
  ) invalid();
  return result.output;
}

export type Draft = { brief: Brief; revision: string; body: string; duration: number; stop?: string };

export async function draftBrief(sources: Source[], target: Target, csrf: string, signal: AbortSignal): Promise<Draft> {
  const answer = await runBrief(DRAFT_VERSION, target.model, sources, csrf, signal);
  const brief = accepted(answer, BRIEF, DRAFT_VERSION);
  const { items, missing, status } = brief;
  const originals = new Map(sources.map((source) => [source.ref, source.text]));
  if (
    !Array.isArray(items) || !Array.isArray(missing) ||
    missing.some((item) => typeof item !== "string" || !item.trim()) || new Set(missing).size !== missing.length ||
    items.some((item) =>
      typeof item?.claim !== "string" || !item.claim.trim() || item.claim.includes("\0") ||
      !Array.isArray(item.evidence) || item.evidence.length !== 1 ||
      !originals.get(item.evidence[0])?.includes(item.claim)
    )
  ) invalid();

  // Only the ordered claim texts cross the boundary. The pack, model and route are fixed by Studio.
  const body = items.map((item) => item.claim).join("\n");
  const draft = { brief, body, revision: answer.result.run_id, duration: answer.duration_ms };
  if (status === "insufficient_evidence" && !items.length && missing.length) {
    return { ...draft, stop: "The sources do not support a draft. Proofreading was skipped." };
  }
  if (status === "review_required" && items.length && missing.length) {
    return { ...draft, stop: "Review the missing evidence before proofreading. The workflow stopped here." };
  }
  if (status !== "draft" || !items.length || missing.length) invalid();
  if (points(body).length > 16384) {
    return { ...draft, stop: "The draft exceeds 16,384 characters. Nothing was truncated or sent for proofreading." };
  }
  return draft;
}

export async function checkDraft(draft: Draft, target: Target, csrf: string, signal: AbortSignal): Promise<Evaluation> {
  if (draft.stop || draft.brief.status !== "draft") invalid();
  // The target can disappear while the first step runs. Never substitute another one.
  const allowed = await approved(PROOFREAD, CHECK_VERSION, signal);
  signal.throwIfAborted();
  if (!allowed.some((candidate) => same(candidate, target))) {
    throw new ApiError(403, "TARGET_NOT_ALLOWED", "The selected model is no longer available.");
  }
  const text = { title: "", body: draft.body };
  const answer = await runProofread(CHECK_VERSION, target.model, text, csrf, signal, draft.revision);
  const report = accepted(answer, PROOFREAD, CHECK_VERSION);
  const terms = report.checks?.terminology?.status;
  const consistency = report.checks?.consistency;
  if (
    report.document_revision !== draft.revision ||
    consistency?.status !== "complete" || !Array.isArray(consistency.fields) || !consistency.fields.includes("body") ||
    !["complete", "limit_reached", "not_configured"].includes(terms ?? "") ||
    report.status !== (terms === "limit_reached" ? "partial" : "complete") ||
    !Array.isArray(report.findings) || report.findings.length > 250 ||
    report.findings.some((finding) =>
      typeof finding?.kind !== "string" || typeof finding.reason !== "string" ||
      !Array.isArray(finding.spans) || !finding.spans.length || finding.spans.length > 8 ||
      finding.spans.some((span) => span?.field !== "body" || span.start < 0 ||
        !Number.isInteger(span.start) || !Number.isInteger(span.end))
    ) ||
    !segments(draft.body, "body", report.findings)
  ) invalid();
  return answer;
}
