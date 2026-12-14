import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { ImportWorkflow } from "../../../src/features/import/ImportWorkflow";

afterEach(() => vi.unstubAllGlobals());

it("shows source quotations and retries confirmation with the same idempotency key", async () => {
  const confirmations: Array<{ key: string; body: Record<string, unknown> }> = [];
    const onSnapshotCreated = vi.fn();
  const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
    if (url === "/api/v1/imports/preview") {
      expect((init?.body as FormData).get("file")).toHaveProperty("name", "memo.docx");
      return Response.json({
        preview_id: "document-preview",
        extraction_method: "document",
        columns: ["source_client_id", "client_name"],
        rows: [{ source_client_id: "DEMO-123", client_name: "Демо-компания" }],
        field_sources: [{ client_name: { quote: "Клиент: Демо-компания", locator: "абзац:1" } }],
        proposed_mapping: {},
        row_count: 1,
        suggested_snapshot_date: null,
        issues: [],
        issues_total: 0,
        warnings: [],
        can_confirm: true,
        expires_at: "2025-09-30T12:15:00Z",
      });
    }
    confirmations.push({
      key: new Headers(init?.headers).get("Idempotency-Key") ?? "",
      body: JSON.parse(init?.body as string),
    });
    if (confirmations.length === 1) {
      return Response.json({ error: { message: "Связь прервалась" } }, { status: 503 });
    }
    return Response.json({ snapshot_id: "snapshot-created", snapshot_date: "2025-09-30", version: 1 });
  });
  vi.stubGlobal("fetch", fetchMock);
  render(<ImportWorkflow onSnapshotCreated={onSnapshotCreated} />);
  const upload = screen.getByLabelText("Файл с организациями");
  expect(upload).toHaveAttribute("accept", expect.stringContaining(".docx"));
  expect(upload).toHaveAttribute("accept", expect.stringContaining(".tsv"));
  fireEvent.change(upload, { target: { files: [new File(["demo"], "memo.docx")] } });
  fireEvent.click(screen.getByRole("button", { name: "Загрузить и проверить" }));
  expect(await screen.findByText("Клиент: Демо-компания")).toBeVisible();
  expect(screen.getByText("абзац:1")).toBeVisible();
  expect(screen.queryByText("Сопоставление колонок")).not.toBeInTheDocument();

  const submit = screen.getByRole("button", { name: "Подтвердить и сохранить один срез" });
  expect(submit).toBeDisabled();
  fireEvent.change(screen.getByLabelText("Подтвердите дату этого среза"), { target: { value: "2025-09-30" } });
  fireEvent.click(submit);
  expect(await screen.findByText("Связь прервалась")).toBeVisible();
  await waitFor(() => expect(submit).toBeEnabled());
  fireEvent.click(submit);
  expect(await screen.findByText("Срез сохранён: 2025-09-30 · версия 1")).toBeVisible();
  expect(onSnapshotCreated).toHaveBeenCalledWith(expect.objectContaining({ snapshot_id: "snapshot-created", snapshot_date: "2025-09-30", version: 1 }));
  expect(confirmations).toHaveLength(2);
  expect(confirmations[0].key).toBeTruthy();
  expect(confirmations[1]).toEqual(confirmations[0]);
  expect(confirmations[0].body).toMatchObject({ column_mapping: {}, snapshot_date: "2025-09-30" });
});
