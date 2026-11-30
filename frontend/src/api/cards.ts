export type CardStatus = "consider" | "caution" | "insufficient_data";
export type ProductState = "present" | "absent" | "disconnected" | "unknown";

export type CardEvidence = {
  evidence_id: string;
  kind: string;
  value: unknown;
  exact_excerpt: string;
  locator: string | null;
  source_name: string;
  source_sha256: string | null;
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

export type EvidenceCard = {
  card_id: string;
  client_id: string;
  source_client_id: string;
  display_name: string;
  snapshot_id?: string;
  run_id?: string;
  card_status: CardStatus;
  product_state: ProductState;
  card_payload: {
    snapshot_date: string;
    snapshot_version: number;
    profile: Record<string, unknown>;
    product: { product_code: string; name: string; description: string };
    product_state: ProductState;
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
  };
  feedback?: Array<{ feedback_id: string; choice: string; reason: string; demo_role: string; created_at: string | null }>;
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

export function submitCardFeedback(
  cardId: string,
  input: { choice: "accepted" | "postponed" | "irrelevant"; reason: string; demo_role: string },
) {
  return request<{ feedback_id: string; choice: string; reason: string; meaning: string }>(
    `/api/v1/cards/${cardId}/feedback`,
    { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(input) },
  );
}
