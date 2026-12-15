export type SnapshotVersionRef = {
  snapshot_id: string;
  snapshot_date: string;
  version: number;
};

export type ClientStateChange = {
  source_client_id: string;
  from_state: "present" | "absent" | "disconnected" | "unknown";
  to_state: "present" | "absent" | "disconnected" | "unknown";
};

export type ComparisonChanges = {
  snapshot_membership: {
    added_count: number;
    added_clients: string[];
    removed_count: number;
    removed_clients: string[];
  };
  filter_membership: {
    entered_count: number;
    entered_clients: string[];
    exited_count: number;
    exited_clients: string[];
  };
  dms_state: {
    changed_count: number;
    changed_clients: ClientStateChange[];
    unknown_to_known_count: number;
    unknown_to_known_clients: string[];
    known_to_unknown_count: number;
    known_to_unknown_clients: string[];
  };
};

export type ComparisonResult = {
  run_id: string;
  run_status: string;
  left_snapshot_id: string;
  right_snapshot_id: string;
  input_snapshot_versions: [SnapshotVersionRef, SnapshotVersionRef];
  applied_filters: Record<string, unknown>;
  filters_hash: string;
  changes: ComparisonChanges;
  result_hash: string | null;
};

async function request<T>(url: string, init?: RequestInit): Promise<T> {
  const response = await fetch(url, init);
  const body = (await response.json().catch(() => null)) as
    | { error?: { message?: string }; detail?: { message?: string } }
    | null;
  if (!response.ok) {
    throw new Error(body?.error?.message ?? body?.detail?.message ?? `Ошибка запроса (${response.status})`);
  }
  return body as T;
}

export function createComparison(input: {
  leftSnapshotId: string;
  rightSnapshotId: string;
  filters: Record<string, unknown>;
  demoRole: string;
}) {
  return request<ComparisonResult>("/api/v1/comparisons", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      left_snapshot_id: input.leftSnapshotId,
      right_snapshot_id: input.rightSnapshotId,
      filters: input.filters,
      demo_role: input.demoRole,
    }),
  });
}

export function fetchComparison(runId: string) {
  return request<ComparisonResult>(`/api/v1/comparisons/${encodeURIComponent(runId)}`);
}
