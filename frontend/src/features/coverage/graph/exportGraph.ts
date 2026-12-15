export type GraphExportInput = {
  snapshotId: string;
  filters: Record<string, unknown>;
  filtersHash: string;
  groupBy: string;
  level: "groups" | "clients";
  includeContext: boolean;
  highlightedClientId: string | null;
  format: "png" | "svg" | "pdf" | "pptx";
  selectedFields: string[];
};

export async function exportGraph(input: GraphExportInput): Promise<Blob> {
  const response = await fetch("/api/v1/exports", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      snapshot_id: input.snapshotId,
      filters: input.filters,
      filters_hash: input.filtersHash,
      group_by: input.groupBy,
      level: input.level,
      include_context: input.includeContext,
      highlighted_client_id: input.highlightedClientId,
      format: input.format,
      selected_fields: input.selectedFields,
      demo_role: "analysis",
    }),
  });
  if (!response.ok) {
    const body = (await response.json().catch(() => null)) as { error?: { message?: string } } | null;
    throw new Error(body?.error?.message ?? `Ошибка экспорта (${response.status})`);
  }
  return response.blob();
}
