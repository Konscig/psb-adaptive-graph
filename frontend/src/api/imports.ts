export type ImportIssue = {
  code: string;
  severity: "error" | "warning";
  row: number | null;
  field: string;
  message: string;
  sources?: Array<FieldSource & { value: string }>;
};

type SourceExcerpt = {
  locator: string;
  quote: string;
  excerpt_sha256: string;
  page?: number;
  bbox?: [number, number, number, number];
};

export type FieldSource = SourceExcerpt & {
  label_locator?: string;
  label_text?: string;
  related_sources?: SourceExcerpt[];
};

export type ImportPreview = {
  preview_id: string;
  columns: string[];
  rows: Array<Record<string, string | null>>;
  proposed_mapping: Record<string, string>;
  row_count: number;
  suggested_snapshot_date: string | null;
  issues: ImportIssue[];
  issues_total: number;
  warnings: string[];
  can_confirm: boolean;
  expires_at: string;
  upload_sha256: string;
  extraction_method?: "document";
  field_sources?: Array<Record<string, FieldSource>>;
  snapshot_date_sources?: FieldSource[];
};

export type Snapshot = {
  snapshot_id: string;
  snapshot_date: string;
  version: number;
  parent_snapshot_id: string | null;
  parent_version?: number | null;
  confirmed_by_demo_role: string | null;
  confirmed_at: string | null;
  content_sha256: string;
  import_report_id: string | null;
  changed_entities: Array<{ source_client_id: string; fields: string[] }>;
};

export type RevisionChange = {
  source_client_id: string;
  field: string;
  value: string | number | null;
};

async function request<T>(url: string, init?: RequestInit): Promise<T> {
  const response = await fetch(url, init);
  const body = (await response.json().catch(() => null)) as
    | { error?: { message?: string }; detail?: { message?: string } }
    | null;

  if (!response.ok) {
    const message = body?.error?.message ?? body?.detail?.message ?? `Ошибка запроса (${response.status})`;
    throw new Error(message);
  }

  return body as T;
}

export async function createImportPreview(file: File, mapping?: Record<string, string>, mode: "auto" | "document" = "auto") {
  const form = new FormData();
  form.append("file", file);
  if (mapping !== undefined) form.append("column_mapping", JSON.stringify(mapping));
  if (mode === "document") form.append("extraction_mode", mode);
  return request<ImportPreview>("/api/v1/imports/preview", { method: "POST", body: form });
}

export async function confirmSnapshot(input: {
  preview_id: string;
  column_mapping: Record<string, string>;
  snapshot_date: string;
  accepted_warnings: string[];
}, idempotencyKey: string = crypto.randomUUID()) {
  return request<Snapshot>("/api/v1/snapshots", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "Idempotency-Key": idempotencyKey,
    },
    body: JSON.stringify({ ...input, demo_role: "administrator" }),
  });
}

export async function listSnapshots(latestOnly = false) {
  return request<{ items: Snapshot[]; page: number; limit: number; total: number }>(
    `/api/v1/snapshots?latest_only=${latestOnly}&limit=200`,
  );
}

export async function createSnapshotRevision(input: {
  snapshotId: string;
  expectedSourceVersion: number;
  changes: RevisionChange[];
  origin?: "manual" | "card_edit";
}) {
  return request<Snapshot>(`/api/v1/snapshots/${input.snapshotId}/revisions`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "Idempotency-Key": crypto.randomUUID(),
    },
    body: JSON.stringify({
      expected_source_version: input.expectedSourceVersion,
      changes: input.changes,
      demo_role: "administrator",
      origin: input.origin ?? "manual",
    }),
  });
}

export type SnapshotHistoryChange = {
  source_client_id: string;
  client_name: string;
  field: string;
  label: string;
  old_value: string | null;
  new_value: string | null;
};

export type SnapshotHistoryDeleted = {
  source_client_id: string;
  client_name: string;
  field: string;
  label: string;
  old_value: string;
};

export type SnapshotHistoryNode = {
  snapshot_id: string;
  transaction_id: string;
  snapshot_date: string;
  version: number;
  parent_snapshot_id: string | null;
  parent_version: number | null;
  source_kind: string;
  transaction_type: string;
  transaction_label: string;
  source_filename: string | null;
  confirmed_by_demo_role: string | null;
  confirmed_at: string | null;
  is_head: boolean;
  is_root: boolean;
  profile_count: number;
  stats: {
    loaded_clients: number;
    changed_fields: number;
    deleted_fields: number;
    profiles: number;
  };
  diff: {
    loaded: Array<{ source_client_id: string; client_name: string; fields: string[] }>;
    loaded_field_counts: Array<{ label: string; count: number }>;
    changed: SnapshotHistoryChange[];
    deleted: SnapshotHistoryDeleted[];
  };
  rollback_target_snapshot_id: string | null;
  rollback_target_version: number | null;
};

export function fetchSnapshotHistory() {
  return request<{ items: SnapshotHistoryNode[]; total: number }>("/api/v1/snapshots/history");
}

export function rollbackSnapshot(
  input: { targetSnapshotId: string; expectedHeadVersion: number },
  idempotencyKey: string = crypto.randomUUID(),
) {
  return request<Snapshot>(`/api/v1/snapshots/${input.targetSnapshotId}/rollback`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "Idempotency-Key": idempotencyKey,
    },
    body: JSON.stringify({
      expected_head_version: input.expectedHeadVersion,
      demo_role: "administrator",
    }),
  });
}

export type DeltaChange = {
  field: string;
  label: string;
  old_value: string | null;
  new_value: string | null;
};

export type DeltaPreview = {
  snapshot_id: string;
  snapshot_date: string;
  version: number;
  preview_id: string;
  filename: string | null;
  changes_count: number;
  changed_clients: Array<{
    source_client_id: string;
    client_name: string;
    row_number: number;
    changes: DeltaChange[];
  }>;
  new_clients: Array<{ source_client_id: string; client_name: string; row_number: number }>;
  unchanged_count: number;
  suggested_snapshot_date: string | null;
  can_confirm: boolean;
  warnings: string[];
  issues: ImportIssue[];
  issues_total: number;
  expires_at: string;
};

export function previewSnapshotDelta(snapshotId: string, previewId: string) {
  return request<DeltaPreview>(`/api/v1/snapshots/${snapshotId}/delta-preview`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ preview_id: previewId }),
  });
}

export function confirmSnapshotDelta(input: {
  snapshotId: string;
  expectedSourceVersion: number;
  previewId: string;
  columnMapping: Record<string, string>;
  snapshotDate: string | null;
  acceptedWarnings: string[];
}, idempotencyKey: string = crypto.randomUUID()) {
  return request<Snapshot>(`/api/v1/snapshots/${input.snapshotId}/delta`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "Idempotency-Key": idempotencyKey,
    },
    body: JSON.stringify({
      preview_id: input.previewId,
      expected_source_version: input.expectedSourceVersion,
      column_mapping: input.columnMapping,
      snapshot_date: input.snapshotDate,
      accepted_warnings: input.acceptedWarnings,
      demo_role: "administrator",
    }),
  });
}
