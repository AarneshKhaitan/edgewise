// Types follow docs/api/openapi.yaml (Health, Ready). Phase 1 serves only these two routes.
export interface Health {
  status: "ok";
  service: string;
  version: string;
  environment: string;
  git_sha: string;
}

export interface Dependency {
  class: "required" | "optional";
  state: "up" | "down" | "timeout";
}

export interface Ready {
  status: "ok" | "degraded" | "unavailable";
  dependencies: Record<string, Dependency>;
  checked_at: string;
}

// Same-origin by default, exactly like api/client.ts: an absolute default bypassed the dev proxy,
// so the browser made a cross-origin request that CORS blocked and the panel read as a fault.
const base = (import.meta.env.VITE_API_URL as string | undefined) ?? "";

export async function fetchHealth(): Promise<Health> {
  const r = await fetch(`${base}/health`);
  if (!r.ok) throw new Error(`health ${r.status}`);
  return r.json();
}

// /ready answers 503 with a valid body when a required dependency is down; that is data, not an error.
export async function fetchReady(): Promise<Ready> {
  const r = await fetch(`${base}/ready`);
  if (r.status !== 200 && r.status !== 503) throw new Error(`ready ${r.status}`);
  return r.json();
}
