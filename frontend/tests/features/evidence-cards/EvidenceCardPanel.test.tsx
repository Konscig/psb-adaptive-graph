import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { EvidenceCardPanel } from "../../../src/features/evidence-cards/EvidenceCardPanel";

afterEach(() => vi.unstubAllGlobals());

function card(id: string, name: string) {
  return {
    card_id: id,
    client_id: `client-${id}`,
    source_client_id: `DEMO-${id}`,
    display_name: name,
    snapshot_id: "snapshot-1",
    run_id: "run-1",
    card_status: "consider",
    product_state: "absent",
    card_payload: {
      snapshot_date: "2026-12-01",
      snapshot_version: 5,
      profile: { display_name: name, city: "Город" },
      product: { product_code: "NBS-DMS", name: "ДМС", description: "" },
      product_state: "absent",
      products: [{ code: "NBS-DMS", name: "ДМС", kind: "nbs", state: "absent" }],
      product_combinations: [],
      facts: [],
      verified_sources: [],
      uncertain_evidence: [],
      contradictions: [],
      information_gaps: [],
      questions: [],
      status_reason: "",
      rules_version: "1",
      data_mode: "synthetic",
      agent_analysis: {
        agent_version: "6",
        model: "test-model",
        kind: "analysis",
        status: "succeeded",
        summary: `Сводка по компании ${name}`,
        proposals: [],
        confirmed_facts: [],
        uncertainties: [],
        sources: [],
        trace: [],
        public_search_status: "not_used",
      },
    },
    feedback: [],
  };
}

it("replaces the agent answer and keeps one panel when switching companies", async () => {
  const cards = [card("1", "Компания Один"), card("2", "Компания Два")];
  const fetchMock = vi.fn(async (url: string) => {
    if (url === "/api/v1/card-runs") {
      return Response.json({
        run_id: "run-1",
        snapshot_id: "snapshot-1",
        snapshot_versions: [{ snapshot_id: "snapshot-1", snapshot_date: "2026-12-01", version: 5 }],
        rules_version: "1",
        run_status: "succeeded",
        applied_filters: {},
        filters_hash: "hash",
        result_hash: "result",
        card_count: 2,
        skipped_present: 0,
        cards,
      });
    }
    if (url === "/api/v1/cards/1") return Response.json(cards[0]);
    if (url === "/api/v1/cards/2") return Response.json(cards[1]);
    if (url.endsWith("/agent-runs")) return Response.json({ items: [] });
    return Response.json({});
  });
  vi.stubGlobal("fetch", fetchMock);

  const { container } = render(<EvidenceCardPanel snapshotId="snapshot-1" filters={{}} role="analysis" />);
  fireEvent.click(screen.getByRole("button", { name: "Показать компании" }));
  await screen.findByText("Сводка по компании Компания Один");
  fireEvent.click(screen.getByRole("button", { name: /Компания Два/ }));
  await screen.findByText("Сводка по компании Компания Два");

  expect(screen.queryByText("Сводка по компании Компания Один")).not.toBeInTheDocument();
  expect(container.querySelectorAll(".redesigned-card-detail")).toHaveLength(1);
  expect(container.querySelectorAll(".company-agent-panel")).toHaveLength(1);
});
