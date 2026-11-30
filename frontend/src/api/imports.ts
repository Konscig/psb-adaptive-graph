export type ImportIssue = {
  code: string;
  severity: "error" | "warning";
  row: number | null;
  field: string;
  message: string;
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

export async function createImportPreview(file: File, mapping?: Record<string, string>) {
  const form = new FormData();
  form.append("file", file);
  if (mapping !== undefined) form.append("column_mapping", JSON.stringify(mapping));
  return request<ImportPreview>("/api/v1/imports/preview", { method: "POST", body: form });
}

export async function confirmSnapshot(input: {
  preview_id: string;
  column_mapping: Record<string, string>;
  snapshot_date: string;
  accepted_warnings: string[];
}) {
  return request<Snapshot>("/api/v1/snapshots", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "Idempotency-Key": crypto.randomUUID(),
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
    }),
  });
}
