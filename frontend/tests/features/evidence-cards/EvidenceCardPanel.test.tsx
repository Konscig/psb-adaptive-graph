import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { EvidenceCardPanel } from "../../../src/features/evidence-cards/EvidenceCardPanel";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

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
        agent_version: "9",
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
  await screen.findByText("Сводка по компании Компания Один");
  fireEvent.click(screen.getByRole("button", { name: /Компания Два/ }));
  await screen.findByText("Сводка по компании Компания Два");

  expect(screen.queryByText("Сводка по компании Компания Один")).not.toBeInTheDocument();
  expect(container.querySelectorAll(".redesigned-card-detail")).toHaveLength(1);
  expect(container.querySelectorAll(".company-agent-panel")).toHaveLength(1);
});

function stubCards(cards: ReturnType<typeof card>[], cardOverrides: Record<string, () => Promise<Response>> = {}) {
  const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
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
        card_count: cards.length,
        skipped_present: 0,
        cards,
      });
    }
    if (cardOverrides[url]) return cardOverrides[url]();
    if (url === "/api/v1/cards/1") return Response.json(cards[0]);
    if (url === "/api/v1/cards/2") return Response.json(cards[1]);
    if (url.endsWith("/agent-runs")) return Response.json({ items: [] });
    if (url.endsWith("/agent-chat")) {
      return Response.json({
        ...cards[0].card_payload.agent_analysis,
        summary: "Ответ по компании Один",
      });
    }
    return Response.json({});
  });
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

it("keeps chat history when reopening the same card", async () => {
  const cards = [card("1", "Компания Один"), card("2", "Компания Два")];
  stubCards(cards);
  render(<EvidenceCardPanel snapshotId="snapshot-1" filters={{}} role="analysis" />);
  await screen.findByText("Сводка по компании Компания Один");
  fireEvent.change(screen.getByLabelText("Вопрос агенту"), { target: { value: "Что известно?" } });
  fireEvent.click(screen.getByRole("button", { name: "Спросить" }));
  await screen.findByText("Ответ по компании Один");
  fireEvent.click(screen.getByRole("button", { name: /Компания Один/ }));
  await waitFor(() => expect(screen.getByText("Ответ по компании Один")).toBeInTheDocument());
  expect(screen.getAllByText("Ответ по компании Один")).toHaveLength(1);
});

it("ignores a stale card response that resolves after a newer selection", async () => {
  const cards = [card("1", "Компания Один"), card("2", "Компания Два")];
  let resolveFirst: (response: Response) => void = () => undefined;
  const first = new Promise<Response>((resolve) => { resolveFirst = resolve; });
  let cardOneCalls = 0;
  stubCards(cards, {
    "/api/v1/cards/1": () => {
      cardOneCalls += 1;
      return cardOneCalls === 1 ? Promise.resolve(Response.json(cards[0])) : first;
    },
  });
  render(<EvidenceCardPanel snapshotId="snapshot-1" filters={{}} role="analysis" />);
  await screen.findByText("Сводка по компании Компания Один");
  fireEvent.click(screen.getByRole("button", { name: /Компания Один/ }));
  fireEvent.click(screen.getByRole("button", { name: /Компания Два/ }));
  await screen.findByRole("heading", { name: "Компания Два" });
  resolveFirst(Response.json(cards[0]));
  await waitFor(() => expect(screen.getByRole("heading", { name: "Компания Два" })).toBeInTheDocument());
  expect(screen.getByText("Сводка по компании Компания Два")).toBeInTheDocument();
  expect(screen.queryByText("Сводка по компании Компания Один")).not.toBeInTheDocument();
});

it("shows companies immediately without auto-generating and runs GigaChat only from the button", async () => {
  const cards = [card("1", "Компания Один"), card("2", "Компания Два")];
  cards.forEach((item) => { delete (item.card_payload as { agent_analysis?: unknown }).agent_analysis; });
  let resolveFirst: (response: Response) => void = () => undefined;
  const firstAnalysis = new Promise<Response>((resolve) => { resolveFirst = resolve; });
  const fetchMock = vi.fn(async (url: string) => {
    if (url === "/api/v1/card-runs") {
      return Response.json({
        run_id: "run-1", snapshot_id: "snapshot-1",
        snapshot_versions: [{ snapshot_id: "snapshot-1", snapshot_date: "2026-12-01", version: 5 }],
        rules_version: "1", run_status: "succeeded", applied_filters: {}, filters_hash: "hash",
        result_hash: "result", card_count: 2, skipped_present: 0, cards,
      });
    }
    if (url === "/api/v1/cards/1") return Response.json(cards[0]);
    if (url === "/api/v1/cards/2") return Response.json(cards[1]);
    if (url === "/api/v1/cards/1/agent-analysis") return firstAnalysis;
    if (url === "/api/v1/cards/2/agent-analysis") {
      return Response.json({
        ...cards[1].card_payload.agent_analysis,
        agent_version: "9", status: "succeeded", summary: "Рекомендации для Компании Два",
        proposals: [], confirmed_facts: [], uncertainties: [], sources: [], trace: [], public_search_status: "not_used",
      });
    }
    if (url.endsWith("/agent-runs")) return Response.json({ items: [] });
    return Response.json({});
  });
  vi.stubGlobal("fetch", fetchMock);
  const { container } = render(<EvidenceCardPanel snapshotId="snapshot-1" filters={{}} role="analysis" />);

  await screen.findByRole("heading", { name: "Компания Один" });
  expect(screen.queryByRole("button", { name: "Показать компании" })).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Сгенерировать рекомендации" })).toBeInTheDocument();
  expect(screen.getByText("Рекомендации GigaChat ещё не сгенерированы")).toBeInTheDocument();
  expect(fetchMock.mock.calls.some(([url]) => String(url).includes("agent-analysis"))).toBe(false);

  fireEvent.click(screen.getByRole("button", { name: "Сгенерировать рекомендации" }));
  expect(await screen.findByRole("status", { name: "" })).toBeInTheDocument();
  expect(screen.getByText(/GigaChat генерирует рекомендации: 0 из 2/)).toBeInTheDocument();
  expect(container.querySelectorAll(".card-ai-indicator.is-loading")).toHaveLength(1);
  expect(container.querySelectorAll(".card-ai-indicator.is-pending")).toHaveLength(1);

  resolveFirst(Response.json({
    ...cards[0].card_payload.agent_analysis,
    agent_version: "9", status: "succeeded", summary: "Рекомендации для Компании Один",
    proposals: [], confirmed_facts: [], uncertainties: [], sources: [], trace: [], public_search_status: "not_used",
  }));
  await waitFor(() => expect(container.querySelectorAll(".card-ai-indicator.is-done")).toHaveLength(2));
  expect(await screen.findByText("Рекомендации для Компании Один")).toBeInTheDocument();
  expect(fetchMock.mock.calls.some(([url]) => url === "/api/v1/cards/1/agent-analysis")).toBe(true);
  expect(fetchMock.mock.calls.some(([url]) => url === "/api/v1/cards/2/agent-analysis")).toBe(true);
});
