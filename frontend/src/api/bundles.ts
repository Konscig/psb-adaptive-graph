export type BundleResult = {
  run_id: string;
  run_status: string;
  snapshot_id: string;
  snapshot_versions: Array<{ snapshot_id: string; snapshot_date: string; version: number }>;
  applied_filters: Record<string, unknown>;
  filters_hash: string;
  result_hash: string | null;
  product_pair: ["NBS-DMS", "NBS-NS"];
  joint_count: number;
  displayed_joint_count: number | null;
  dms_known_count: number;
  ns_known_count: number;
  total_count: number;
  unknown_counts: { dms: number; ns: number };
  share_of_dms_group: number | null;
  share_of_ns_group: number | null;
  low_n: number;
  is_suppressed: boolean;
  reason: string | null;
  explanation: string;
  data_mode: "synthetic";
};

async function request<T>(url: string, init?: RequestInit): Promise<T> {
  const response = await fetch(url, init);
  const body = (await response.json().catch(() => null)) as
    | { error?: { message?: string }; detail?: { message?: string } }
    | null;
  if (!response.ok) throw new Error(body?.error?.message ?? body?.detail?.message ?? `Ошибка запроса (${response.status})`);
  return body as T;
}

export function createBundleAnalysis(snapshotId: string, filters: Record<string, unknown>, lowN: number, demoRole: string) {
  return request<BundleResult>("/api/v1/bundle-analyses", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ snapshot_id: snapshotId, filters, low_n: lowN, demo_role: demoRole }),
  });
}

export function fetchBundleHistory(snapshotId: string) {
  return request<{ items: BundleResult[]; page: number; limit: number; total: number }>(
    `/api/v1/bundle-analyses?snapshot_id=${encodeURIComponent(snapshotId)}&limit=20`,
  );
}
