/** Shapes and error codes come from contracts/openapi.yaml. */
export type Role = "viewer" | "operator" | "admin";

export type User = { id: string; username: string; role: Role };

/** ConsoleSession. The CSRF token stays in memory only. */
export type Session = { user: User; csrf_token: string; idle_expires_at: string; expires_at: string };

export type Enrollment = { username: string; totp_secret: string; otpauth_uri: string; expires_at: string };

/** ReadyResponse. */
export type Ready = {
  ready: boolean;
  device_profile: string;
  maintenance_mode: boolean;
  dependencies: Record<string, "ok" | "down">;
};

export type Text = { title: string; body: string };

export type Field = "title" | "body";

/** Zero-based Unicode code points, start inclusive and end exclusive. */
export type Span = { field: Field; start: number; end: number; text: string };

/** Finding, or TerminologyFinding with a source and a review reason. */
export type Finding = {
  kind: string;
  severity: "major" | "minor";
  action: "review" | "suggest";
  spans: Span[];
  replacement: string | null;
  reason: string;
  source?: string;
  review_reason?: string | null;
};

/** EvaluationThinking. Null means that thinking is off. */
export type Thinking = { model: string; max_tokens: number; max_seconds: number } | null;

/** PlaygroundCapabilityPreview. */
export type Preview = {
  capability_id: string;
  version: string;
  execution: "local";
  external_allowed: false;
  limitations: string[];
  targets: { model: string; default: boolean; allowed: boolean; reason: string; thinking: Thinking }[];
};

/** The terminology check of GlossaryFindingReport. */
export type Terms = { glossary: string | null; status: "complete" | "limit_reached" | "not_configured" };

/** PlaygroundCapabilityResult. The output schema belongs to the pinned version. */
export type PlaygroundResult<T> = {
  model: string;
  duration_ms: number;
  result: {
    run_id: string;
    capability_id: string;
    version: string;
    locale: Language;
    review_status: "required";
    decision: { execution: "local"; external_actions: false };
    output: T;
  };
};

export type Evaluation = PlaygroundResult<Output>;
export type Source = { ref: string; text: string };
export type Brief = {
  status: "draft" | "review_required" | "insufficient_evidence";
  items: { claim: string; evidence: string[] }[];
  missing: string[];
};

/** FindingReport or GlossaryFindingReport. Only the second one has a glossary. */
type Output = {
  document_revision: string;
  status: "complete" | "partial";
  findings: Finding[];
  glossary?: string | null;
  checks?: { consistency: { status: string; fields: Field[] }; terminology?: { status: Terms["status"] } };
};

/** EvaluationSet. */
export type EvaluationSet = {
  id: string;
  locale?: string;
  version: string;
  title: string;
  capability_id: string;
  capability_versions: string[];
  cases: number;
  clean: number;
  contradictory: number;
  ambiguous: number;
  expected_errors: number;
};

/** EvaluationRunRequest. */
export type EvaluationPlan = {
  glossary?: string;
  set_id: string;
  set_version: string;
  capability_version: string;
  models: string[];
  repeats: number;
};

/** EvaluationRun. */
export type EvaluationRun = {
  glossary?: string;
  id: string;
  set: { id: string; version: string; title: string; sha256: string };
  capability_id: string;
  capability_version: string;
  targets: { slot: "A" | "B"; model: string; engine_model: string; thinking: Thinking; confirmed_models: string[] }[];
  repeats: number;
  planned: number;
  finished: number;
  state: "running" | "completed" | "incomplete" | "cancelled";
  waiting: string | null;
  stop_reason: string | null;
  created_by: string;
  created_at: string;
  finished_at: string | null;
  cancelled_by: string | null;
};

export type AutoMark = "correct" | "wrong_place" | "false" | "unscored" | "terminology";

/** EvaluationTrial. `findings` is present only for a single case. */
export type Trial = {
  terminology?: "complete" | "limit_reached";
  position: number;
  case_id: string;
  slot: "A" | "B";
  repeat: number;
  state: "pending" | "answered" | "refused" | "failed" | "blocked";
  code: string | null;
  confirmed_model: string | null;
  duration_ms: number | null;
  marks: AutoMark[];
  conflicts: ("correct" | "wrong_place" | "missed")[];
  reviews: { finding: number; verdict: "correct" | "false"; marked_by: string; marked_at: string }[];
  findings?: Finding[];
};

/** EvaluationCase. */
export type Case = {
  id: string;
  group: "short" | "long";
  words: number;
  verdict: "clean" | "contradiction" | "ambiguous";
  expected_errors: number;
};

/** EvaluationReport. */
export type Report = { run: EvaluationRun; cases: Case[]; trials: Trial[] };

/** EvaluationCaseReport. Each expected error has sides, and each side has one or more places. */
export type CaseReport = {
  case: Case;
  input: { title: string | null; body: string };
  expected: Span[][][];
  note: string;
  trials: Trial[];
};

export type Language = "tr" | "en";

/** GlossaryEntry. */
export type GlossaryEntry = { id: string; variants: string[]; preferred: string; reason: string; exceptions?: string[] };

/** GlossaryDraft, which is also the format of an exported file. */
export type GlossaryFile = { glossary_id: string; language: Language; entries: GlossaryEntry[] };

export type GlossaryConflict = {
  entry_ids: [string, string];
  reason: "SAME_VARIANT" | "PREFERRED_IS_VARIANT" | "EXCEPTION_IS_VARIANT";
};

/** One item of GlossaryOverview. */
export type GlossarySummary = {
  glossary: string;
  language: Language;
  status: "draft" | "published";
  entry_count: number;
  created_at: string;
  published_at: string | null;
  published_by: string | null;
};

/** GlossaryOverview. */
export type GlossaryOverview = {
  tenant_id: string;
  active: string | null;
  required: boolean;
  versions: GlossarySummary[];
};

/** GlossaryVersion. */
export type GlossaryVersion = {
  glossary: string;
  language: Language;
  status: "draft" | "published";
  created_at: string;
  published_at: string | null;
  conflicts: GlossaryConflict[];
  entries: GlossaryEntry[];
};

export type GlossarySample = { glossary: string; status: "complete" | "limit_reached"; findings: Finding[] };

export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string | undefined,
    message: string,
    /** Seconds to wait, from Retry-After. */
    readonly retryAfter?: number,
  ) {
    super(message);
  }
}

type Options = { body?: unknown; csrf?: string; signal?: AbortSignal; match?: string };

export async function request(method: string, path: string, { body, csrf, signal, match }: Options = {}): Promise<Response> {
  const response = await fetch(path, {
    method,
    signal,
    mode: "same-origin",
    redirect: "error",
    headers: {
      ...(match && { "If-Match": match }),
      ...(body !== undefined && { "Content-Type": "application/json" }),
      ...(csrf && { "X-CSRF-Token": csrf }),
    },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (response.ok) return response;
  const answer = (await response.json().catch(() => null)) as {
    detail?: { error?: { code?: string; message?: string } };
  } | null;
  const error = answer?.detail?.error;
  throw new ApiError(
    response.status,
    error?.code,
    error?.message ?? `The gateway returned HTTP ${response.status}`,
    Number(response.headers.get("Retry-After")) || undefined,
  );
}

export const isSignedOut = (error: unknown) => error instanceof ApiError && error.code === "UNAUTHORIZED";

/** Null when nobody is signed in. */
export async function getSession(signal?: AbortSignal): Promise<Session | null> {
  try {
    return await (await request("GET", "/v1/console/session", { signal })).json();
  } catch (error) {
    if (isSignedOut(error)) return null;
    throw error;
  }
}

export async function signIn(body: { username: string; password: string; code: string }): Promise<Session> {
  return (await request("POST", "/v1/console/session", { body })).json();
}

export async function signOut(csrf: string): Promise<void> {
  try {
    await request("DELETE", "/v1/console/session", { csrf });
  } catch (error) {
    if (!isSignedOut(error)) throw error;
  }
}

export async function startSetup(setup_token: string, signal?: AbortSignal): Promise<Enrollment> {
  return (await request("POST", "/v1/console/setup", { body: { setup_token }, signal })).json();
}

export async function completeSetup(body: { setup_token: string; password: string; code: string }): Promise<void> {
  await request("POST", "/v1/console/setup/complete", { body });
}

const PACKS = "/v1/admin/playground/capabilities";
export const BRIEF = "publishing.brief";
export const PROOFREAD = "publishing.proofread";
type Pack = typeof BRIEF | typeof PROOFREAD;
/** 0.2.0 adds the terminology check. Stored comparisons have their own versions. */
export const VERSIONS = ["0.1.0", "0.2.0"];
export const PLAYGROUND = "__platform_playground__";

/** Reads configuration only. It calls no model. */
export async function previewPack(pack: Pack, version: string, signal?: AbortSignal): Promise<Preview> {
  return (await request("GET", `${PACKS}/${pack}/versions/${version}`, { signal })).json();
}

export function previewProofread(version: string, signal?: AbortSignal) {
  return previewPack(PROOFREAD, version, signal);
}

async function runPack<T>(
  pack: Pack,
  model: string,
  run: object,
  csrf: string,
  signal: AbortSignal,
): Promise<PlaygroundResult<T>> {
  const answer = await (await request("POST", `${PACKS}/${pack}/run`, { body: { model, run }, csrf, signal })).json();
  if (answer.model !== model) {
    throw new ApiError(502, "MODEL_MISMATCH", "Another model answered");
  }
  return answer;
}

export function runBrief(version: string, model: string, sources: Source[], csrf: string, signal: AbortSignal) {
  return runPack<Brief>(BRIEF, model, { version, locale: "tr", sources, input: {} }, csrf, signal);
}

export async function runProofread(
  version: string,
  model: string,
  { title, body }: Text,
  csrf: string,
  signal: AbortSignal,
  revision = "console",
): Promise<Evaluation> {
  const input = { document_revision: revision, language: "tr", ...(title.trim() && { title }), body };
  const run = { version, locale: "tr", input };
  return runPack<Output>(PROOFREAD, model, run, csrf, signal);
}

const EVALUATIONS = "/v1/admin/evaluations";

export async function getEvaluationSets(signal?: AbortSignal): Promise<EvaluationSet[]> {
  return (await (await request("GET", `${EVALUATIONS}/sets`, { signal })).json()).sets;
}

export async function getEvaluationRuns(signal?: AbortSignal): Promise<EvaluationRun[]> {
  return (await (await request("GET", `${EVALUATIONS}/runs`, { signal })).json()).runs;
}

export async function startEvaluation(plan: EvaluationPlan, csrf: string): Promise<EvaluationRun> {
  return (await request("POST", `${EVALUATIONS}/runs`, { body: plan, csrf })).json();
}

const runPath = (id: string) => `${EVALUATIONS}/runs/${encodeURIComponent(id)}`;

export async function getReport(id: string, signal?: AbortSignal): Promise<Report> {
  return (await request("GET", runPath(id), { signal })).json();
}

export async function getCase(id: string, name: string, signal?: AbortSignal): Promise<CaseReport> {
  return (await request("GET", `${runPath(id)}/cases/${encodeURIComponent(name)}`, { signal })).json();
}

export async function cancelEvaluation(id: string, csrf: string): Promise<EvaluationRun> {
  return (await request("POST", `${runPath(id)}/cancel`, { csrf })).json();
}

export async function deleteEvaluation(id: string, csrf: string): Promise<void> {
  await request("DELETE", runPath(id), { csrf });
}

export async function markFinding(
  id: string,
  position: number,
  finding: number,
  verdict: "correct" | "false" | null,
  csrf: string,
): Promise<void> {
  await request("PUT", `${runPath(id)}/trials/${position}/findings/${finding}/mark`, { body: { verdict }, csrf });
}

export async function getTenants(signal?: AbortSignal): Promise<string[]> {
  const { tenants } = await (await request("GET", "/v1/admin/tenants", { signal })).json();
  return tenants.map((tenant: { tenant_id: string }) => tenant.tenant_id);
}

export type AccessFields = { name: string; permissions: string[] };
export type AppAccess = AccessFields & {
  access_id: string;
  tenant_id: string;
  status: "active" | "disabled" | "revoked";
  secrets: {
    secret_id: string;
    status: "active" | "expired" | "revoked";
    created_at: string;
    expires_at: string | null;
    last_used_at: string | null;
  }[];
};

export type Issued = { access: AppAccess; secret_id: string; secret: string };
export type AccessChange =
  | { action: "create"; body: AccessFields }
  | { action: "update"; id: string; body: Partial<AccessFields> | { disabled: boolean } }
  | { action: "rotate"; id: string; body: { overlap_seconds: number } }
  | { action: "revoke"; id: string; secret?: string };

const accessPath = (tenant: string) => `/v1/admin/tenants/${encodeURIComponent(tenant)}/access`;

export async function getAccess(tenant: string, signal?: AbortSignal): Promise<AppAccess[]> {
  const { access } = await (await request("GET", accessPath(tenant), { signal })).json();
  return access;
}

export async function changeAccess(tenant: string, change: AccessChange, csrf: string): Promise<Issued | AppAccess> {
  const base = accessPath(tenant);
  if (change.action === "create") return (await request("POST", base, { body: change.body, csrf })).json();
  const path = `${base}/${encodeURIComponent(change.id)}`;
  switch (change.action) {
    case "update":
      return (await request("PATCH", path, { body: change.body, csrf })).json();
    case "rotate":
      return (await request("POST", `${path}/rotate`, { body: change.body, csrf })).json();
    case "revoke": {
      const url = change.secret ? `${path}/secrets/${encodeURIComponent(change.secret)}` : path;
      return (await request("DELETE", url, { csrf })).json();
    }
  }
}

const glossaryPath = (tenant: string) => `/v1/admin/tenants/${encodeURIComponent(tenant)}/glossary`;

export async function getGlossaries(tenant: string, signal?: AbortSignal): Promise<GlossaryOverview> {
  return (await request("GET", glossaryPath(tenant), { signal })).json();
}

export async function getGlossaryVersion(tenant: string, glossary: string, signal?: AbortSignal): Promise<GlossaryVersion> {
  return (await request("GET", `${glossaryPath(tenant)}/versions/${glossary}`, { signal })).json();
}

/** Stores a draft with the next version number. */
export async function createGlossaryDraft(tenant: string, body: GlossaryFile, csrf: string): Promise<GlossaryVersion> {
  return (await request("POST", `${glossaryPath(tenant)}/versions`, { body, csrf })).json();
}

export async function publishGlossary(tenant: string, glossary: string, csrf: string): Promise<GlossaryVersion> {
  return (await request("POST", `${glossaryPath(tenant)}/versions/${glossary}/publish`, { csrf })).json();
}

export async function activateGlossary(
  tenant: string,
  body: { glossary: string; required: boolean },
  csrf: string,
): Promise<GlossaryOverview> {
  return (await request("PUT", `${glossaryPath(tenant)}/active`, { body, csrf })).json();
}

/** Calls no model and stores nothing. */
export async function checkGlossary(tenant: string, glossary: string, text: string, csrf: string): Promise<GlossarySample> {
  return (await request("POST", `${glossaryPath(tenant)}/versions/${glossary}/check`, { body: { text }, csrf })).json();
}

export async function getReady(signal?: AbortSignal): Promise<Ready> {
  const response = await fetch("/ready", { signal });
  const body = (await response.json().catch(() => null)) as Partial<Ready> | null;
  // A gateway that is not ready can answer with an error status and a valid body.
  if (typeof body?.ready !== "boolean" || !body.dependencies) {
    throw new Error(`Gateway returned HTTP ${response.status}`);
  }
  return body as Ready;
}
