export type CardStatus = "consider" | "caution" | "insufficient_data";
export type ProductState = "present" | "absent" | "disconnected" | "unknown" | "not_observed";

export type CardEvidence = {
  evidence_id: string;
  kind: string;
  data_mode?: "synthetic" | "upload";
  value: unknown;
  exact_excerpt: string;
  locator: string | null;
  source_name: string;
  source_sha256: string | null;
  upload_origin?: string | null;
  as_of_date: string | null;
  observed_at: string | null;
  link_status: string;
  link_basis: string | null;
};

export type AIResultValue = {
  kind: string;
  value: string | number;
  model_version: string;
  exact_excerpt: string;
  evidence_status: "ai_unverified";
};

export type CardFeedback = {
  feedback_id: string;
  choice: string;
  reason: string;
  demo_role: string;
  created_at: string | null;
};

export type RecommendationMatrix = {
  scale: string;
  families: Array<{ code: string; label: string; description: string }>;
  parameters: Array<{
    parameter: string;
    scores: Record<string, number | null>;
    signals: Array<"profile" | "manager_note">;
  }>;
};

export type AgentAnswer = {
  run_id?: string | null;
  agent_version: string;
  model: string;
  kind: "analysis" | "chat";
  status: "succeeded" | "partial";
  summary: string;
  proposals: Array<{ product_code: string; product_name: string; client_state: ProductState; reason: string; question: string }>;
  confirmed_facts: Array<{ label: string; value: string; source_ids: string[] }>;
  uncertainties: string[];
  sources: Array<{ source_id: string; name: string; locator?: string | null; url?: string | null }>;
  public_search_status: "checked" | "cached" | "unavailable" | "not_used";
  trace: Array<{ index: number; node: string; tool?: string | null; initiator: "policy" | "model" | "graph"; arguments: Record<string, unknown>; status: string; output_summary?: string | null; sources: string[]; duration_ms: number }>;
};

export type AgentRunSummary = { run_id: string; question?: string | null; created_at?: string | null; trace_count: number; status: "started" | "succeeded" | "partial" | "failed"; summary: string; error_code?: string | null };
export type AgentRunDetail = AgentRunSummary & Pick<AgentAnswer, "trace">;

export type EvidenceCard = {
  card_id: string;
  client_id: string;
  source_client_id: string;
  display_name: string;
  snapshot_id?: string;
  run_id?: string;
  card_status: CardStatus;
  product_state: ProductState;
  connected_product_count?: number;
  is_active?: boolean;
  card_payload: {
    snapshot_date: string;
    snapshot_version: number;
    profile: Record<string, unknown>;
    product: { product_code: string; name: string; description: string };
    product_state: ProductState;
    products: Array<{
      code: string;
      name: string;
      kind?: "nbs" | "bank" | "unknown";
      state: ProductState;
      connected_at?: string | null;
      disconnected_at?: string | null;
    }>;
    product_combinations: Array<{
      observed_product_code: string;
      observed_product_name: string;
      other_product_code: string;
      other_product_name: string;
      other_state: ProductState;
    }>;
    product_recommendations?: Array<{
      product_code: string;
      product_name: string;
      current_state: ProductState;
      shared_products: string[];
      peer_count: number;
      support_count: number;
      peer_ids: string[];
      reason: string;
      next_step: string;
      qualification_question: string;
      model_question?: string;
      model_name?: string;
    }>;
    recommendation_matrix?: RecommendationMatrix;
    facts: Array<{ kind: string; values: unknown[]; evidence: CardEvidence[] }>;
    verified_sources: CardEvidence[];
    uncertain_evidence: CardEvidence[];
    contradictions: Array<{ kind: string; values: unknown[] }>;
    information_gaps: string[];
    questions: string[];
    status_reason: string;
    rules_version: string;
    data_mode: "synthetic";
    ai_result?: AIResultValue | null;
    agent_analysis?: AgentAnswer;
  };
  feedback?: CardFeedback[];
};

export type CardRun = {
  run_id: string;
  snapshot_id: string;
  snapshot_versions: Array<{ snapshot_id: string; snapshot_date: string; version: number }>;
  rules_version: string;
  run_status: string;
  applied_filters: Record<string, unknown>;
  filters_hash: string;
  result_hash: string;
  card_count: number;
  skipped_present: number;
  cards: EvidenceCard[];
};

async function request<T>(url: string, init?: RequestInit): Promise<T> {
  const response = await fetch(url, init);
  const body = (await response.json().catch(() => null)) as
    | { error?: { message?: string }; detail?: { message?: string } }
    | null;
  if (!response.ok) {
    throw new Error(body?.error?.message ?? body?.detail?.message ?? `Ошибка запроса (${response.status})`);
  }
  return body as T;
}

export function createCardRun(snapshotId: string, filters: Record<string, unknown>, demoRole: string) {
  return request<CardRun>("/api/v1/card-runs", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ snapshot_id: snapshotId, filters, rules_version: "1", demo_role: demoRole }),
  });
}

export function fetchCard(cardId: string) {
  return request<EvidenceCard>(`/api/v1/cards/${cardId}`);
}

export function analyzeCard(cardId: string, force = false, signal?: AbortSignal, generationId?: string) {
  return request<AgentAnswer>(`/api/v1/cards/${cardId}/agent-analysis${force ? "?force=true" : ""}`, {
    method: "POST",
    headers: generationId ? { "X-Generation-ID": generationId } : undefined,
    signal,
  });
}

export function cancelCardAnalysis(cardId: string, generationId: string) {
  return request<{ cancel_requested: boolean }>(
    `/api/v1/cards/${cardId}/agent-analysis/cancel?generation_id=${encodeURIComponent(generationId)}`,
    { method: "POST" },
  );
}

export function chatWithAgent(cardId: string, question: string, history: Array<{ role: "user" | "assistant"; content: string }>) {
  return request<AgentAnswer>(`/api/v1/cards/${cardId}/agent-chat`, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ question, history }),
  });
}

export function fetchAgentRuns(cardId: string) {
  return request<{ items: AgentRunSummary[] }>(`/api/v1/cards/${cardId}/agent-runs`);
}

export function fetchAgentRun(cardId: string, runId: string) {
  return request<AgentRunDetail>(`/api/v1/cards/${cardId}/agent-runs/${runId}`);
}

export function submitCardFeedback(
  cardId: string,
  input: { choice: "accepted" | "postponed" | "irrelevant"; reason: string; demo_role: string },
) {
  return request<{ feedback_id: string; choice: string; reason: string; meaning: string; created_at: string | null }>(
    `/api/v1/cards/${cardId}/feedback`,
    { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(input) },
  );
}
