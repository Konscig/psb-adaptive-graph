import type { Snapshot } from "./imports";

export type CoverageAggregate = {
  group: string;
  present: number;
  absent: number;
  disconnected: number;
  unknown: number;
  total: number;
  known_count: number;
  unknown_count: number;
  observed_share: number | null;
};

export type CoverageNode = {
  id: string;
  type: "group" | "client" | "product" | "bank_product";
  label: string;
  source_client_id?: string;
  inn?: string | null;
  dms_state?: "present" | "absent" | "disconnected" | "unknown";
  total?: number;
};

export type CoverageGraphResponse = {
  snapshot_id: string;
  group_by: string;
  level: string;
  nodes: CoverageNode[];
  edges: Array<{ source: string; target: string; type: string }>;
  aggregates: CoverageAggregate[];
  legend: Array<{ state: string; label: string; cue: string }>;
  applied_filters: Record<string, unknown>;
  filters_hash: string;
  excluded_by_unknown: Record<string, number>;
  truncated: boolean;
  aggregated: boolean;
};

export type SnapshotFacets = {
  region: string[];
  regional_centers: string[];
  segment: string[];
  city: string[];
  activity_type: string[];
  context_products: Array<{ product_id: string; code: string; label: string }>;
};

async function getJson<T>(url: string): Promise<T> {
  const response = await fetch(url);
  const body = (await response.json().catch(() => null)) as
    | { error?: { message?: string }; detail?: { message?: string } }
    | null;
  if (!response.ok) {
    throw new Error(body?.error?.message ?? body?.detail?.message ?? `Ошибка запроса (${response.status})`);
  }
  return body as T;
}

export function fetchSnapshotFacets(snapshotId: string) {
  return getJson<Snapshot & { facets: SnapshotFacets }>(`/api/v1/snapshots/${snapshotId}`);
}

export function fetchCoverageGraph(params: URLSearchParams) {
  return getJson<CoverageGraphResponse>(`/api/v1/coverage/graph?${params.toString()}`);
}

export function searchCoverageClients(snapshotId: string, query: string, filters?: URLSearchParams) {
  const params = new URLSearchParams(filters);
  params.set("snapshot_id", snapshotId);
  params.set("q", query);
  params.set("limit", "50");
  return getJson<{ items: Array<{ source_client_id: string }>; total: number }>(`/api/v1/clients?${params.toString()}`);
}
