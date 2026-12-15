import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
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
      id: "product:NBS-DMS", type: "product", code: "NBS-DMS", label: "ДМС", kind: "nbs", category: "Страхование",
      total: 2, present: 2, absent: 0, disconnected: 0, unknown: 0, not_observed: 0,
      known_count: 2, observed_count: 2, share: 1,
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
      activity_type: "Торговля", employee_count: 50, is_active: null, connected_product_count: 1,
      product_states: [{ code: "NBS-DMS", name: "ДМС", state: "present" }],
    },
  ],
  edges: [
    { source: "client:DEMO-001", target: "product:NBS-DMS", type: "product_state", state: "present" },
    { source: "client:DEMO-002", target: "product:NBS-DMS", type: "product_state", state: "present" },
  ],
  aggregates: [],
  product_summaries: [],
  legend: [],
  applied_filters: {},
  filters_hash: "a".repeat(64),
  excluded_by_unknown: {},
  truncated: false,
  aggregated: false,
};

it("builds a product → segment → region → company tree and opens a company card", () => {
  const onOpenCompany = vi.fn();
  render(<CoverageGraph graph={graph} highlightedClientId={null} onOpenCompany={onOpenCompany} />);
  expect(screen.getByText("ПРОДУКТЫ")).toBeInTheDocument();
  expect(screen.getByText("СЕГМЕНТЫ")).toBeInTheDocument();
  expect(screen.getByText("РЕГИОНАЛЬНЫЕ ЦЕНТРЫ")).toBeInTheDocument();
  expect(screen.getByText("КОМПАНИИ")).toBeInTheDocument();
  expect(screen.getByText("ДМС")).toBeInTheDocument();
  expect(screen.getAllByText("Приволжский").length).toBeGreaterThan(0);
  expect(screen.getByText("СБ")).toBeInTheDocument();
  expect(screen.getByText("КБ")).toBeInTheDocument();
  const leaf = screen.getByRole("button", { name: /ООО Демо Два: открыть сведения/ });
  fireEvent.click(leaf);
  const dialog = screen.getByRole("dialog", { name: "ООО Демо Два" });
  expect(within(dialog).getByText("DEMO-002 · ИНН DEMO-0000000018")).toBeInTheDocument();
  fireEvent.keyDown(window, { key: "Escape" });
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  fireEvent.click(leaf);
  const reopened = screen.getByRole("dialog", { name: "ООО Демо Два" });
  fireEvent.click(within(reopened).getByRole("button", { name: "Открыть карточку компании →" }));
  expect(onOpenCompany).toHaveBeenCalledWith("DEMO-002");
});

it("shows only connected companies and explains when none match", () => {
  const noConnections: CoverageGraphResponse = {
    ...graph,
    nodes: [
      graph.nodes[0],
      { ...graph.nodes[1], product_states: [{ code: "NBS-DMS", name: "ДМС", state: "absent" }] },
    ],
    edges: [],
  };
  render(<CoverageGraph graph={noConnections} highlightedClientId={null} searchQuery="демо" />);
  expect(screen.queryByRole("button", { name: /открыть сведения/ })).not.toBeInTheDocument();
  expect(screen.getByText(/нет компаний с подключённым выбранным продуктом/i)).toBeInTheDocument();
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
