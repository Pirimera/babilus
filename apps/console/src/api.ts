/** ReadyResponse in contracts/openapi.yaml. */
export type Ready = {
  ready: boolean;
  device_profile: string;
  maintenance_mode: boolean;
  dependencies: Record<string, "ok" | "down">;
};

export async function getReady(signal?: AbortSignal): Promise<Ready> {
  const response = await fetch("/api/ready", { signal });
  const body = (await response.json().catch(() => null)) as Partial<Ready> | null;
  // A gateway that is not ready can answer with an error status and a valid body.
  if (typeof body?.ready !== "boolean" || !body.dependencies) {
    throw new Error(`Gateway returned HTTP ${response.status}`);
  }
  return body as Ready;
}
