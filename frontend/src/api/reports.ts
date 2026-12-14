export type ReportFormat = "pdf" | "pptx" | "xlsx";
export type ReportSourceKind = "coverage" | "bundle";

export type ReportMetadata = {
  report_id: string;
  run_id: string;
  snapshot_versions: Array<{ snapshot_id: string; snapshot_date: string; version: number }>;
  filters_hash: string;
  selected_fields: string[];
  format: ReportFormat;
  generated_at: string | null;
  content_sha256: string;
  status: string;
  synthetic_label: string;
  download_url: string;
};

async function request<T>(url: string, init?: RequestInit): Promise<T> {
  const response = await fetch(url, init);
  const body = (await response.json().catch(() => null)) as
    | { error?: { message?: string }; detail?: { message?: string } }
    | null;
  if (!response.ok) throw new Error(body?.error?.message ?? body?.detail?.message ?? `Ошибка запроса (${response.status})`);
  return body as T;
}

export function createReport(input: {
  sourceKind: ReportSourceKind;
  snapshotId: string;
  runId?: string;
  filters?: Record<string, unknown>;
  filtersHash: string;
  format: ReportFormat;
  selectedFields: string[];
  companyFields?: string[];
  demoRole: string;
}) {
  return request<ReportMetadata>("/api/v1/reports", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      source_kind: input.sourceKind,
      snapshot_id: input.snapshotId,
      ...(input.runId ? { run_id: input.runId } : {}),
      filters: input.filters ?? {},
      filters_hash: input.filtersHash,
      format: input.format,
      selected_fields: input.selectedFields,
      company_fields: input.companyFields ?? [],
      demo_role: input.demoRole,
    }),
  });
}

export function fetchReports() {
  return request<{ items: ReportMetadata[]; page: number; limit: number; total: number }>("/api/v1/reports?limit=100");
}
