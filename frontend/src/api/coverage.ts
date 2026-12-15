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
  code?: string;
  kind?: "nbs" | "bank";
  category?: string | null;
  source_client_id?: string;
  client_id?: string;
  inn?: string | null;
  dms_state?: "present" | "absent" | "disconnected" | "unknown";
  region?: string | null;
  segment?: string | null;
  city?: string | null;
  activity_type?: string | null;
  employee_count?: number | null;
  is_active?: boolean | null;
  connected_product_count?: number;
  bank_product_context?: string[];
  dms_connected_at?: string | null;
  dms_disconnected_at?: string | null;
  present?: number;
  absent?: number;
  disconnected?: number;
  unknown?: number;
  known_count?: number;
  observed_share?: number | null;
  total?: number;
  not_observed?: number;
  observed_count?: number;
  share?: number | null;
  product_states?: ProductStateSummary[];
};

export type ProductState = "present" | "absent" | "disconnected" | "unknown" | "not_observed";
export type ProductStateSummary = {
  code: string;
  name: string;
  kind?: "nbs" | "bank" | "unknown";
  category?: string | null;
  state: ProductState;
  connected_at?: string | null;
  disconnected_at?: string | null;
};
export type ProductSummary = {
  code: string;
  label: string;
  kind: "nbs" | "bank";
  category: string | null;
  total: number;
  present: number;
  absent: number;
  disconnected: number;
  unknown: number;
  not_observed: number;
  observed_count: number;
  known_count: number;
  share: number | null;
};

export type CoverageGraphResponse = {
  snapshot_id: string;
  group_by: string;
  level: string;
  nodes: CoverageNode[];
  edges: Array<{ source: string; target: string; type: string; state?: ProductState }>;
  aggregates: CoverageAggregate[];
  product_summaries: ProductSummary[];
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
  products: Array<{
    product_id: string;
    code: string;
    name: string;
    kind: "nbs" | "bank";
    category: string | null;
    source_label: string;
    source_cell: string | null;
    description: string;
    qualification_question: string;
    terms_status: string;
    observed_count: number;
    state_counts: { present: number; absent: number; disconnected: number; unknown: number };
  }>;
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
