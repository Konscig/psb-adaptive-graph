import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import { CoverageDashboard } from "../../../src/features/coverage/CoverageDashboard";

const snapshots = {
  items: [{ snapshot_id: "snap-1", snapshot_date: "2026-11-30", version: 1 }],
  page: 1,
  limit: 50,
  total: 1,
};

const snapshotDetails = {
  snapshot_id: "snap-1",
  snapshot_date: "2026-11-30",
  version: 1,
  facets: {
    region: ["Уральский"],
    regional_centers: ["Уральский"],
    segment: ["средний"],
    city: ["Город-А"],
    activity_type: ["ИТ-услуги"],
    context_products: [],
    products: [
      { product_id: "p-bank", code: "BANK-CONTEXT-SETTLEMENT", name: "Расчётный счёт", kind: "bank", category: "Банковские продукты", source_label: "Расчётный счёт", source_cell: "данные!O3", observed_count: 12, state_counts: { present: 12, absent: 0, disconnected: 0, unknown: 0 } },
      { product_id: "p-dms", code: "NBS-DMS", name: "ДМС", kind: "nbs", category: "Страхование", source_label: "ДМС", source_cell: "данные!B6", observed_count: 12, state_counts: { present: 6, absent: 4, disconnected: 1, unknown: 1 } },
    ],
  },
};

const graph = {
  nodes: [],
  edges: [],
  aggregates: [{
    group: "Все клиенты",
    present: 6,
    absent: 4,
    disconnected: 1,
    unknown: 1,
    total: 12,
    known_count: 11,
    unknown_count: 1,
    observed_share: 6 / 11,
  }],
  product_summaries: [{ code: "NBS-DMS", label: "ДМС", kind: "nbs", category: "Страхование", total: 12, present: 6, absent: 4, disconnected: 1, unknown: 1, not_observed: 0, observed_count: 12, known_count: 11, share: 6 / 11 }],
  legend: [
    { state: "present", label: "Есть" },
    { state: "absent", label: "Не обнаружен" },
    { state: "disconnected", label: "Отключён" },
    { state: "unknown", label: "Неизвестно" },
  ],
  applied_filters: {},
  filters_hash: "a".repeat(64),
  excluded_by_unknown: {},
  truncated: false,
  aggregated: false,
};

describe("CoverageDashboard", () => {
  beforeEach(() => {
    vi.stubGlobal("fetch", vi.fn((input: RequestInfo | URL) => {
      const url = String(input);
      const payload = url.includes("/bundle-analyses?")
        ? { items: [], page: 1, limit: 20, total: 0 }
        : url.includes("/reports?")
          ? { items: [], page: 1, limit: 100, total: 0 }
        : url.includes("/snapshots?")
          ? snapshots
          : url.includes("/snapshots/")
            ? snapshotDetails
            : graph;
      return Promise.resolve(new Response(JSON.stringify(payload), { status: 200 }));
    }));
  });

  it("shows the product summary with clear state labels", async () => {
    render(<CoverageDashboard />);

    expect(await screen.findByText(/Что известно по выбранным продуктам/)).toBeInTheDocument();
    expect(screen.getAllByText(/не подключён/i).length).toBeGreaterThan(0);
    expect(screen.getAllByText(/без статуса/i).length).toBeGreaterThan(0);
  });
});
