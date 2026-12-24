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

/** Finding. */
export type Finding = {
  kind: string;
  severity: "major" | "minor";
  action: "review" | "suggest";
  spans: Span[];
  replacement: string | null;
  reason: string;
};

/** PlaygroundCapabilityPreview. */
export type Preview = {
  capability_id: string;
  version: string;
  execution: "local";
  external_allowed: false;
  limitations: string[];
  targets: { model: string; default: boolean; allowed: boolean; reason: string }[];
};

/** PlaygroundCapabilityResult for a document capability. */
export type Evaluation = {
  model: string;
  duration_ms: number;
  result: { capability_id: string; version: string; output: { findings: Finding[] } };
};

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

type Options = { body?: unknown; csrf?: string; signal?: AbortSignal };

async function request(method: string, path: string, { body, csrf, signal }: Options = {}): Promise<Response> {
  const response = await fetch(path, {
    method,
    signal,
    headers: {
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

const PROOFREAD = "/v1/admin/playground/capabilities/publishing.proofread";
const VERSION = "0.1.0";

/** Reads configuration only. It calls no model. */
export async function previewProofread(signal?: AbortSignal): Promise<Preview> {
  return (await request("GET", `${PROOFREAD}/versions/${VERSION}`, { signal })).json();
}

export async function runProofread(
  model: string,
  { title, body }: Text,
  csrf: string,
  signal: AbortSignal,
): Promise<Evaluation> {
  const input = { document_revision: "console", language: "tr", ...(title.trim() && { title }), body };
  const run = { version: VERSION, locale: "tr", input };
  const answer: Evaluation = await (
    await request("POST", `${PROOFREAD}/run`, { body: { model, run }, csrf, signal })
  ).json();
  if (answer.model !== model) {
    throw new ApiError(502, "MODEL_MISMATCH", "Another model answered");
  }
  return answer;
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
