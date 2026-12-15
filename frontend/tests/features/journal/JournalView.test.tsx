import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { JournalView } from "../../../src/features/journal/JournalView";
import { recordInteraction } from "../../../src/features/journal/interactionEvents";

const items = [
  {
    event_id: "event-1",
    operation_id: "operation-1",
    event_type: "imports.preview",
    phase: "succeeded",
    occurred_at: "2026-11-30T12:00:00Z",
    demo_role: "administrator",
    snapshot_ids: [], snapshot_versions: [], analysis_run_id: null, report_id: null,
    import_report_id: null, previous_event_id: null, outcome_code: "PREVIEW_CREATED",
    duration_ms: 12, message_code: null, parameters: { format: "csv" },
  },
  {
    event_id: "event-2",
    operation_id: "operation-2",
    event_type: "exports.graph",
    phase: "failed",
    occurred_at: "2026-11-30T11:59:00Z",
    demo_role: "analysis",
    snapshot_ids: [], snapshot_versions: [], analysis_run_id: null, report_id: null,
    import_report_id: null, previous_event_id: null, outcome_code: "EXPORT_RENDER_FAILED",
    duration_ms: 8, message_code: "EXPORT_RENDER_FAILED", parameters: { format: "png" },
  },
];

describe("JournalView", () => {
  beforeEach(() => {
    vi.stubGlobal("fetch", vi.fn((input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith("/event-1")) return Promise.resolve(new Response(JSON.stringify(items[0]), { status: 200 }));
      const search = new URL(url, "http://localhost").searchParams;
      const eventType = search.get("event_type");
      const demoRole = search.get("demo_role");
      const filtered = items.filter((item) => (!eventType || item.event_type === eventType) && (!demoRole || item.demo_role === demoRole));
      return Promise.resolve(new Response(JSON.stringify({ items: filtered, page: 1, limit: 50, total: filtered.length }), { status: 200 }));
    }));
  });

  it("lists events, filters them, and opens safe linked details", async () => {
    render(<JournalView />);
    const eventList = await screen.findByRole("list");
    expect(within(eventList).getByText("Предпросмотр загрузки")).toBeInTheDocument();
    expect(within(eventList).getByText("Экспорт графа")).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("Тип события"), { target: { value: "imports.preview" } });
    await waitFor(() => expect(within(eventList).queryByText("Экспорт графа")).not.toBeInTheDocument());

    fireEvent.click(screen.getByRole("button", { name: /Предпросмотр загрузки/ }));
    expect(await screen.findByRole("complementary", { name: "Детали события" })).toBeInTheDocument();
    expect(within(screen.getByRole("complementary", { name: "Детали события" })).getByText("PREVIEW_CREATED")).toBeInTheDocument();
  });
});

describe("recordInteraction", () => {
  it("sends a filter hash and synthetic mode without entered values", () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response("{}", { status: 201 }));
    vi.stubGlobal("fetch", fetchMock);

    recordInteraction("ui.filters_changed", {
      demoRole: "analysis",
      snapshotId: "snapshot-id",
      filtersHash: "a".repeat(64),
    });

    expect(fetchMock).toHaveBeenCalledWith("/api/v1/events/interactions", expect.objectContaining({
      method: "POST",
      body: JSON.stringify({
        event_type: "ui.filters_changed",
        demo_role: "analysis",
        snapshot_id: "snapshot-id",
        filters_hash: "a".repeat(64),
        data_mode: "synthetic",
      }),
    }));
  });
});
