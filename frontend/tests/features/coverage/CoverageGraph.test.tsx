import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { CoverageGraph } from "../../../src/features/coverage/graph/CoverageGraph";
import type { CoverageGraphResponse } from "../../../src/api/coverage";

afterEach(cleanup);

const graph: CoverageGraphResponse = {
  snapshot_id: "snap-1",
  group_by: "regional_center",
  level: "clients",
  nodes: [
    {
      id: "product:NBS-DMS", type: "product", label: "ДМС", kind: "nbs", category: "Страхование",
      total: 2, present: 1, absent: 1, disconnected: 0, unknown: 0, not_observed: 0,
      known_count: 2, observed_count: 2, share: 0.5,
    },
    {
      id: "client:DEMO-001", type: "client", label: "ООО Демо Один", source_client_id: "DEMO-001",
      inn: "DEMO-0000000000", region: "Приволжский", segment: "СБ", city: "Казань",
      activity_type: "Машиностроение", employee_count: 100, is_active: null, connected_product_count: 1,
      product_states: [{ code: "NBS-DMS", name: "ДМС", state: "present" }],
    },
    {
      id: "client:DEMO-002", type: "client", label: "ООО Демо Два", source_client_id: "DEMO-002",
      inn: "DEMO-0000000018", region: "Приволжский", segment: "КБ", city: "Казань",
      activity_type: "Торговля", employee_count: 50, is_active: null, connected_product_count: 0,
      product_states: [{ code: "NBS-DMS", name: "ДМС", state: "absent" }],
    },
  ],
  edges: [
    { source: "client:DEMO-001", target: "product:NBS-DMS", type: "product_state", state: "present" },
    { source: "client:DEMO-002", target: "product:NBS-DMS", type: "product_state", state: "absent" },
  ],
  aggregates: [],
  product_summaries: [],
  legend: [],
  applied_filters: { regional_centers: ["Приволжский"], segments: ["КБ"] },
  filters_hash: "a".repeat(64),
  excluded_by_unknown: {},
  truncated: false,
  aggregated: false,
};

it("shows active filter and search nodes, and opens a company card from a node", () => {
  const onOpenCompany = vi.fn();
  render(<CoverageGraph graph={graph} highlightedClientId={null} searchQuery="Кама" onOpenCompany={onOpenCompany} />);
  expect(screen.getByText("Региональный центр")).toBeInTheDocument();
  expect(screen.getByText("Приволжский")).toBeInTheDocument();
  expect(screen.getByText("Сегмент")).toBeInTheDocument();
  expect(screen.getByText("Поиск по компаниям")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: /ООО Демо Два/ }));
  fireEvent.click(screen.getByRole("button", { name: "Открыть карточку компании →" }));
  expect(onOpenCompany).toHaveBeenCalledWith("DEMO-002");
});

it("changes graph scale from the zoom toolbar", () => {
  const { container } = render(<CoverageGraph graph={graph} highlightedClientId={null} />);
  const value = () => container.querySelector(".graph-zoom-value")?.textContent;
  expect(value()).toBe("100%");
  fireEvent.click(screen.getByRole("button", { name: "Увеличить масштаб" }));
  expect(value()).toBe("110%");
  fireEvent.click(screen.getByRole("button", { name: "Уменьшить масштаб" }));
  fireEvent.click(screen.getByRole("button", { name: "Уменьшить масштаб" }));
  expect(value()).toBe("90%");
  fireEvent.click(screen.getByRole("button", { name: "100%", exact: true }));
  expect(value()).toBe("100%");
});
