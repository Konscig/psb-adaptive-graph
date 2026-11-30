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

  it("shows known denominator, unknown count, synthetic badge, legend, and analysis role", async () => {
    render(<CoverageDashboard />);

    expect(await screen.findByText(/известное состояние ДМС/)).toBeInTheDocument();
    expect(screen.getAllByText("СИНТЕТИЧЕСКИЕ ДАННЫЕ").length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText(/Пользователь анализа/)).toBeInTheDocument();
    expect(screen.getAllByText(/Неизвестно/).length).toBeGreaterThan(0);
    expect(screen.getAllByText("Не обнаружен").length).toBeGreaterThan(0);
  });
});
