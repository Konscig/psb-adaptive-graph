import { useEffect, useMemo, useRef, useState } from "react";
import { analyzeCard, cancelCardAnalysis, createCardRun, fetchCard, type AgentAnswer, type CardRun, type EvidenceCard, type ProductState } from "../../api/cards";
import type { Snapshot } from "../../api/imports";
import type { DemoRole } from "../coverage/DemoRoleSwitcher";
import { CardFeedbackForm } from "./CardFeedbackForm";
import { CompanyAgentPanel } from "./CompanyAgentPanel";
import { CompanyEditModal } from "./CompanyEditModal";
import { RecommendationMatrix } from "./RecommendationMatrix";
import { recordInteraction } from "../journal/interactionEvents";

const STATE_LABELS: Record<ProductState, { label: string; tone: string }> = {
  present: { label: "Есть", tone: "present" },
  absent: { label: "Не подключён", tone: "absent" },
  disconnected: { label: "Отключён", tone: "disconnected" },
  unknown: { label: "Статус не указан", tone: "unknown" },
  not_observed: { label: "Нет записи", tone: "not-observed" },
};

const FACT_LABELS: Record<string, string> = {
  city: "Город", region: "Регион", inn: "ИНН", client_name: "Название компании",
  source_client_id: "ID клиента", segment: "Сегмент", activity_type: "Вид деятельности",
  employee_count: "Численность сотрудников", dms_connected_at: "ДМС подключён с",
  dms_disconnected_at: "ДМС отключён с", ns_connected_at: "НС подключён с",
  ns_disconnected_at: "НС отключён с", dms_state: "ДМС", ns_state: "Страхование от НС",
  bank_product_context: "Банковский контекст", note: "Заметка менеджера",
  warning: "Предупреждение", risk: "Риск", concern: "Замечание", restriction: "Ограничение",
};
const factLabel = (kind: string) => FACT_LABELS[kind] ?? "Сведение из источника";

type CardAiStatus = "idle" | "pending" | "generating" | "done" | "partial" | "error";
type ActiveGeneration = { controller: AbortController; cardId: string; generationId: string };

const AI_STATUS_TEXT: Record<CardAiStatus, string> = {
  idle: "Рекомендации GigaChat ещё не сгенерированы",
  pending: "В очереди на генерацию рекомендаций",
  generating: "GigaChat генерирует рекомендации для этой компании",
  done: "Рекомендации GigaChat готовы",
  partial: "GigaChat вернул неполный ответ",
  error: "Ошибка генерации рекомендаций",
};

function signalGenerationCancellation(active: ActiveGeneration) {
  void cancelCardAnalysis(active.cardId, active.generationId).catch(() => undefined);
  active.controller.abort();
}

function AiIndicator({ status }: { status: CardAiStatus }) {
  const loading = status === "generating" || status === "pending";
  return (
    <span
      className={`card-ai-indicator is-${status === "generating" ? "loading" : status}`}
      title={AI_STATUS_TEXT[status]}
      aria-label={AI_STATUS_TEXT[status]}
    >
      {loading ? <span className="ui-spinner" aria-hidden="true" /> : status === "done" ? "✓" : status === "partial" || status === "error" ? "!" : "AI"}
    </span>
  );
}

function gapLabel(gap: string, products: EvidenceCard["card_payload"]["products"]) {
  if (gap.startsWith("product_state_")) {
    const [state, code] = gap.slice("product_state_".length).split(":");
    const name = products.find((item) => item.code === code)?.name ?? "Продукт";
    return state === "unknown" ? `${name}: запись есть, статус не указан` : `${name}: записи в срезе нет`;
  }
  if (gap === "verified_client_facts_not_available") return "Нет подтверждённых сведений о компании для обоснования предложения";
  if (gap === "conflicting_evidence_needs_review") return "Источники расходятся — нужно уточнить актуальное значение";
  if (gap.startsWith("unverified_")) return `Не подтверждена привязка сведения: ${factLabel(gap.slice(11))}`;
  return "Нужно уточнить сведения из источника";
}

function display(value: unknown) {
  if (value === null || value === undefined || value === "") return "Не указано";
  if (typeof value === "string") {
    const states: Record<string, string> = { present: "Подключён", absent: "Не подключён", disconnected: "Отключён", unknown: "Статус не указан", not_observed: "Нет записи о подключении" };
    return states[value] ?? value;
  }
  return typeof value === "string" || typeof value === "number" ? String(value) : JSON.stringify(value);
}

function EvidenceSource({ evidence }: { evidence: EvidenceCard["card_payload"]["verified_sources"][number] }) {
  const href = evidence.locator?.match(/^https?:\/\//) ? evidence.locator : null;
  return (
    <figure className="evidence-source">
      <blockquote>{evidence.exact_excerpt}</blockquote>
      <figcaption>
        {evidence.data_mode === "upload" ? "Файл загрузки: " : "Источник: "}{evidence.source_name}
        {evidence.upload_origin ? ` · тип источника ${evidence.upload_origin}` : ""}
        {href ? <> · <a href={href} target="_blank" rel="noreferrer">открыть источник</a></> : evidence.locator ? ` · ${evidence.locator}` : ""}
        {evidence.as_of_date ? ` · дата факта ${evidence.as_of_date}` : " · дата факта не указана"}
      </figcaption>
    </figure>
  );
}

export function EvidenceCardPanel({
  snapshotId,
  filters,
  role,
  focusClientId = null,
  onCompanyUpdated,
}: {
  snapshotId: string;
  filters: Record<string, unknown>;
  role: DemoRole;
  focusClientId?: string | null;
  onCompanyUpdated?: (snapshot: Snapshot, sourceClientId: string) => void;
}) {
  const [run, setRun] = useState<CardRun | null>(null);
  const [selected, setSelected] = useState<EvidenceCard | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [agentResults, setAgentResults] = useState<Record<string, AgentAnswer>>({});
  const [generationStatuses, setGenerationStatuses] = useState<Record<string, CardAiStatus>>({});
  const [generationErrors, setGenerationErrors] = useState<Record<string, string>>({});
  const [generationRunning, setGenerationRunning] = useState(false);
  const [generationCurrentId, setGenerationCurrentId] = useState<string | null>(null);
  const [generationProgress, setGenerationProgress] = useState({ done: 0, total: 0 });
  const [generationNotice, setGenerationNotice] = useState("");
  const [editOpen, setEditOpen] = useState(false);
  const requestSeq = useRef(0);
  const generationSeq = useRef(0);
  const generationAbortRef = useRef<ActiveGeneration | null>(null);
  const listRef = useRef<HTMLElement | null>(null);
  const selectedCardRef = useRef<EvidenceCard | null>(null);
  selectedCardRef.current = selected;
  const focusRef = useRef(focusClientId);
  focusRef.current = focusClientId;
  const filterKey = useMemo(() => JSON.stringify(filters), [filters]);

  useEffect(() => {
    if (generationAbortRef.current) signalGenerationCancellation(generationAbortRef.current);
    generationAbortRef.current = null;
    const requestId = ++requestSeq.current;
    const generationId = ++generationSeq.current;
    setRun(null);
    setSelected(null);
    setLoading(true);
    setError("");
    setAgentResults({});
    setGenerationStatuses({});
    setGenerationErrors({});
    setGenerationRunning(false);
    setGenerationCurrentId(null);
    setGenerationProgress({ done: 0, total: 0 });
    setGenerationNotice("");
    setEditOpen(false);
    if (!snapshotId) {
      setLoading(false);
      return undefined;
    }
    void (async () => {
      try {
        const result = await createCardRun(snapshotId, filters, role);
        if (requestId !== requestSeq.current || generationId !== generationSeq.current) return;
        const focus = focusRef.current;
        const target = (focus ? result.cards.find((card) => card.source_client_id === focus) : null) ?? result.cards[0];
        const targetCard = target ? await fetchCard(target.card_id) : null;
        if (requestId !== requestSeq.current || generationId !== generationSeq.current) return;
        setRun(result);
        setSelected(targetCard);
      } catch (reason) {
        if (requestId === requestSeq.current) {
          setError(reason instanceof Error ? reason.message : "Не удалось подготовить карточки");
        }
      } finally {
        if (requestId === requestSeq.current) setLoading(false);
      }
    })();
    return () => {
      requestSeq.current += 1;
      generationSeq.current += 1;
      if (generationAbortRef.current) signalGenerationCancellation(generationAbortRef.current);
      generationAbortRef.current = null;
    };
  }, [snapshotId, filterKey]);

  useEffect(() => {
    if (!focusClientId || !run) return;
    const target = run.cards.find((card) => card.source_client_id === focusClientId);
    if (target && selected?.card_id !== target.card_id) void openCard(target.card_id);
  }, [focusClientId]);

  function scrollCardInList(list: HTMLElement, cardId: string, center = false) {
    const button = list.querySelector<HTMLElement>(`[data-card-id="${cardId}"]`);
    if (!button) return;
    const listRect = list.getBoundingClientRect();
    const buttonRect = button.getBoundingClientRect();
    if (listRect.height <= 0) return;
    if (center) {
      list.scrollTop += (buttonRect.top + buttonRect.height / 2) - (listRect.top + listRect.height / 2);
      return;
    }
    const margin = 8;
    if (buttonRect.top < listRect.top + margin) {
      list.scrollTop -= listRect.top + margin - buttonRect.top;
    } else if (buttonRect.bottom > listRect.bottom - margin) {
      list.scrollTop += buttonRect.bottom - listRect.bottom + margin;
    }
  }

  useEffect(() => {
    if (!selected || !run) return;
    const list = listRef.current;
    if (!list) return;
    const scrollToSelected = () => scrollCardInList(list, selected.card_id);
    if (typeof requestAnimationFrame === "function") {
      const frame = requestAnimationFrame(scrollToSelected);
      return () => cancelAnimationFrame(frame);
    }
    scrollToSelected();
  }, [selected?.card_id, run?.run_id]);

  useEffect(() => {
    if (!generationRunning || !generationCurrentId) return;
    const list = listRef.current;
    if (!list) return;
    const scrollToCurrent = () => scrollCardInList(list, generationCurrentId, true);
    if (typeof requestAnimationFrame === "function") {
      const frame = requestAnimationFrame(scrollToCurrent);
      return () => cancelAnimationFrame(frame);
    }
    scrollToCurrent();
  }, [generationRunning, generationCurrentId]);

  function savedAnalysis(card: EvidenceCard): AgentAnswer | undefined {
    return agentResults[card.card_id] ?? card.card_payload.agent_analysis;
  }

  function isReady(answer?: AgentAnswer): boolean {
    return Boolean(answer && answer.agent_version === "10" && answer.status === "succeeded");
  }

  function aiStatus(card: EvidenceCard): CardAiStatus {
    if (generationRunning && generationCurrentId === card.card_id) return "generating";
    const explicit = generationStatuses[card.card_id];
    if (explicit) return explicit;
    const answer = savedAnalysis(card);
    if (answer?.agent_version === "10") return answer.status === "succeeded" ? "done" : "partial";
    return "idle";
  }

  async function runCards(cards: EvidenceCard[], force: boolean) {
    const seq = generationSeq.current;
    if (!cards.length) return;
    const controller = new AbortController();
    const generationId = crypto.randomUUID();
    const previousStatuses = { ...generationStatuses };
    const previousErrors = { ...generationErrors };
    generationAbortRef.current = { controller, cardId: cards[0].card_id, generationId };
    setGenerationRunning(true);
    setGenerationCurrentId(null);
    setGenerationNotice("");
    setGenerationProgress({ done: 0, total: cards.length });
    setGenerationErrors((previous) => {
      const next = { ...previous };
      cards.forEach((card) => { delete next[card.card_id]; });
      return next;
    });
    setGenerationStatuses((previous) => {
      const next = { ...previous };
      cards.forEach((card) => { next[card.card_id] = "pending"; });
      return next;
    });
    let done = 0;
    let failed = 0;
    const processed = new Set<string>();
    for (const card of cards) {
      if (seq !== generationSeq.current || controller.signal.aborted) break;
      setGenerationCurrentId(card.card_id);
      setGenerationStatuses((previous) => ({ ...previous, [card.card_id]: "generating" }));
      try {
        generationAbortRef.current = { controller, cardId: card.card_id, generationId };
        const answer = await analyzeCard(card.card_id, force, controller.signal, generationId);
        if (seq !== generationSeq.current) return;
        processed.add(card.card_id);
        setAgentResults((previous) => ({ ...previous, [card.card_id]: answer }));
        if (selectedCardRef.current?.card_id === card.card_id) {
          try {
            const refreshedCard = await fetchCard(card.card_id);
            if (seq === generationSeq.current) {
              setSelected((current) => current?.card_id === card.card_id ? refreshedCard : current);
            }
          } catch {
            // Keep the existing card detail if its matrix refresh fails.
          }
        }
        if (answer.status === "succeeded") {
          setGenerationStatuses((previous) => ({ ...previous, [card.card_id]: "done" }));
        } else {
          failed += 1;
          setGenerationStatuses((previous) => ({ ...previous, [card.card_id]: "partial" }));
          setGenerationErrors((previous) => ({
            ...previous,
            [card.card_id]: "Модель вернула неполный ответ. Повторите генерацию или нажмите «Повторить анализ» в карточке.",
          }));
        }
      } catch (reason) {
        if (seq !== generationSeq.current) return;
        if (controller.signal.aborted) break;
        processed.add(card.card_id);
        failed += 1;
        const message = reason instanceof Error ? reason.message : "Не удалось получить рекомендации";
        setGenerationStatuses((previous) => ({ ...previous, [card.card_id]: "error" }));
        setGenerationErrors((previous) => ({ ...previous, [card.card_id]: message }));
      }
      done += 1;
      if (seq !== generationSeq.current) return;
      setGenerationProgress({ done, total: cards.length });
    }
    if (seq !== generationSeq.current) return;
    if (controller.signal.aborted) {
      setGenerationStatuses((previous) => {
        const next = { ...previous };
        for (const card of cards) {
          if (processed.has(card.card_id)) continue;
          if (previousStatuses[card.card_id]) next[card.card_id] = previousStatuses[card.card_id];
          else delete next[card.card_id];
        }
        return next;
      });
      setGenerationErrors((previous) => {
        const next = { ...previous };
        for (const card of cards) {
          if (processed.has(card.card_id)) continue;
          if (previousErrors[card.card_id]) next[card.card_id] = previousErrors[card.card_id];
          else delete next[card.card_id];
        }
        return next;
      });
    }
    setGenerationRunning(false);
    setGenerationCurrentId(null);
    if (generationAbortRef.current?.controller === controller) generationAbortRef.current = null;
    setGenerationNotice(controller.signal.aborted
      ? `Генерация остановлена: обработано ${done} из ${cards.length}. Остальные карточки не запускались.`
      : failed
        ? `Генерация завершена: готово ${done - failed} из ${done}, неполных или с ошибкой — ${failed}.`
        : `Рекомендации готовы: ${done}.`);
  }

  function startGeneration() {
    if (!run || loading || generationRunning) return;
    const pending = run.cards.filter((card) => !isReady(savedAnalysis(card)));
    if (!pending.length) {
      setGenerationNotice("Рекомендации уже сгенерированы для всех компаний.");
      return;
    }
    const selectedPending = selected && !isReady(savedAnalysis(selected))
      ? pending.find((card) => card.card_id === selected.card_id)
      : undefined;
    const ordered = selectedPending
      ? [selectedPending, ...pending.filter((card) => card.card_id !== selectedPending.card_id)]
      : pending;
    void runCards(ordered, false);
  }

  function startSelectedGeneration() {
    if (!selected || loading || generationRunning) return;
    if (isReady(savedAnalysis(selected))) {
      setGenerationNotice("Рекомендации для выбранной компании уже готовы.");
      return;
    }
    void runCards([selected], false);
  }

  function cancelGeneration() {
    if (generationAbortRef.current) signalGenerationCancellation(generationAbortRef.current);
  }

  function retryCard(cardId: string) {
    if (generationRunning) return;
    const card = run?.cards.find((item) => item.card_id === cardId) ?? (selected?.card_id === cardId ? selected : undefined);
    if (!card) return;
    void runCards([card], true);
  }

  async function openCard(cardId: string) {
    const requestId = ++requestSeq.current;
    setError("");
    try {
      const card = await fetchCard(cardId);
      if (requestId !== requestSeq.current) return;
      setSelected(card);
      recordInteraction("cards.opened", { demoRole: role, snapshotId, resourceId: cardId });
    } catch (reason) {
      if (requestId === requestSeq.current) {
        setError(reason instanceof Error ? reason.message : "Не удалось открыть карточку");
      }
    }
  }

  const products = selected?.card_payload.products ?? [];
  const profile = selected?.card_payload.profile ?? {};
  const profileItems = [
    { label: "ИНН", value: profile.inn },
    { label: "Региональный центр", value: profile.region }, { label: "Сегмент", value: profile.segment },
    { label: "Город", value: profile.city }, { label: "Вид деятельности", value: profile.activity_type },
    { label: "Сотрудники", value: profile.employee_count },
    { label: "Активность", value: profile.is_active == null ? null : profile.is_active ? "Активный клиент" : "Не активный клиент" },
  ].filter((item) => item.value !== null && item.value !== undefined && item.value !== "");
  const stateSummary = (card: EvidenceCard) => (card.card_payload.products ?? [])
    .map((item) => `${item.name}: ${STATE_LABELS[item.state].label}`).join(" · ") || "Состояния продуктов не записаны";
  const readyCount = run ? run.cards.filter((card) => isReady(savedAnalysis(card))).length : 0;
  const selectedAnalysis = selected ? agentResults[selected.card_id] ?? selected.card_payload.agent_analysis : undefined;
  const selectedGenerating = Boolean(generationRunning && selected && generationCurrentId === selected.card_id);
  const currentCardName = generationCurrentId
    ? run?.cards.find((card) => card.card_id === generationCurrentId)?.display_name
    : undefined;

  return (
    <section className="workspace-card evidence-card-panel redesigned-evidence-panel" aria-labelledby="evidence-cards-title">
      <div className="section-heading cards-panel-heading">
        <div><p className="eyebrow">Текущий срез · выбранные продукты</p><h2 id="evidence-cards-title">Карточки компаний и оснований</h2></div>
        <div className="cards-generation-controls">
          {run && <span className="cards-generation-summary">GigaChat: {readyCount} из {run.card_count} готовы</span>}
          {generationRunning ? (
            <>
              <button className="button button-primary cards-generate-button" type="button" disabled>
                <span className="ui-spinner" aria-hidden="true" />
                Генерирую… {generationProgress.done} из {generationProgress.total}
              </button>
              <button className="button button-secondary" type="button" onClick={cancelGeneration}>
                Отменить генерацию
              </button>
            </>
          ) : (
            <>
              <button
                className="button button-primary cards-generate-button"
                type="button"
                onClick={() => void startGeneration()}
                disabled={!run || loading}
              >
                Сгенерировать рекомендации
              </button>
              <button
                className="button button-secondary"
                type="button"
                onClick={startSelectedGeneration}
                disabled={!selected || loading || (selected != null && isReady(savedAnalysis(selected)))}
              >
                Сгенерировать только эту карточку
              </button>
            </>
          )}
        </div>
      </div>
      <p className="field-hint">Компании загружаются сразу. Рекомендации GigaChat запускаются только по кнопке; индикатор на карточках показывает прогресс.</p>
      {generationRunning && (
        <p role="status" className="cards-generation-status">
          <span className="ui-spinner" aria-hidden="true" />
          GigaChat генерирует рекомендации: {generationProgress.done} из {generationProgress.total}
          {currentCardName ? ` · сейчас: ${currentCardName}` : ""}
        </p>
      )}
      {generationNotice && (
        <p role="status" className={`notice ${generationNotice.startsWith("Генерация завершена") ? "notice-warning" : "notice-success"}`}>
          {generationNotice}
        </p>
      )}
      {error && <p role="alert" className="notice notice-error">{error}</p>}
      {loading && <p role="status" className="field-hint">Загружаю компании…</p>}
      {run && (
        <>
          <p className="field-hint">Срез {run.snapshot_versions[0]?.snapshot_date}, версия {run.snapshot_versions[0]?.version} · компаний: {run.card_count}</p>
          <div className="evidence-card-layout">
            <nav ref={listRef} className="evidence-card-list" aria-label="Компании в выбранном срезе">
              {run.cards.map((card) => (
                <button className="evidence-card-choice" type="button" key={card.card_id} data-card-id={card.card_id} onClick={() => void openCard(card.card_id)} aria-current={selected?.card_id === card.card_id ? "true" : undefined}>
                  <span className="card-choice-heading">
                    <strong>{card.display_name}</strong>
                    <AiIndicator status={aiStatus(card)} />
                  </span>
                  <span>{card.source_client_id}</span>
                  {typeof card.connected_product_count === "number" && (
                    <em className={card.connected_product_count > 0 ? "card-client-badge has-products" : "card-client-badge no-products"}>
                      {card.connected_product_count > 0 ? `Клиент с продуктами: ${card.connected_product_count}` : "Нет подключённых продуктов"}
                    </em>
                  )}
                  <small>{stateSummary(card)}</small>
                </button>
              ))}
            </nav>
            {selected && (
              <article key={selected.card_id} className="evidence-card-detail redesigned-card-detail" aria-labelledby="evidence-card-name">
                <div className="section-heading">
                  <div><p className="eyebrow">{selected.source_client_id} · синтетический профиль</p><h3 id="evidence-card-name">{selected.display_name}</h3></div>
                  <div className="card-detail-tools">
                    <span className="card-source-version">Срез {selected.card_payload.snapshot_date} · v{selected.card_payload.snapshot_version}</span>
                    {role === "administrator" && (
                      <button type="button" className="button button-secondary card-edit-button" onClick={() => setEditOpen(true)}>
                        Изменить данные
                      </button>
                    )}
                  </div>
                </div>
                <dl className="card-facts-grid">{profileItems.map((item) => <div key={item.label}><dt>{item.label}</dt><dd>{display(item.value)}</dd></div>)}</dl>
                {profileItems.length === 0 && <p className="field-hint">Характеристики профиля в этом срезе не указаны.</p>}
                <h4>Продукты в выбранном срезе</h4>
                <div className="evidence-product-states">
                  {products.map((item) => (
                    <div className={`evidence-product-state state-${STATE_LABELS[item.state].tone}`} key={item.code}>
                      <span className="evidence-state-dot" /><strong>{item.name}</strong><span>{STATE_LABELS[item.state].label}</span>
                      {item.connected_at && <small>Подключён с {item.connected_at}</small>}
                      {item.disconnected_at && <small>Отключён с {item.disconnected_at}</small>}
                    </div>
                  ))}
                  {products.length === 0 && <p className="field-hint">Состояния продуктов не сохранены для этой карточки.</p>}
                </div>
                <p className="field-hint">«Нет записи» и «Статус не указан» не означают, что продукт отсутствует у клиента.</p>
                <RecommendationMatrix matrix={selected.card_payload.recommendation_matrix} />
                <CompanyAgentPanel
                  cardId={selected.card_id}
                  initial={selectedAnalysis}
                  generating={selectedGenerating}
                  generationError={generationErrors[selected.card_id] ?? ""}
                  onRetry={() => retryCard(selected.card_id)}
                />
                <details className="card-primary-evidence"><summary>Первичные факты и источники ({selected.card_payload.facts.length})</summary>
                  {selected.card_payload.facts.length ? selected.card_payload.facts.map((fact, index) => (
                    <section className="card-fact" key={`${fact.kind}-${index}`}>
                      <h5>{factLabel(fact.kind)}: {fact.values.map(display).join(", ")}</h5>
                      {fact.evidence.map((item) => <EvidenceSource key={item.evidence_id} evidence={item} />)}
                    </section>
                  )) : <p>В этом срезе нет связанных подтверждённых фактов.</p>}
                  {selected.card_payload.contradictions.length > 0 && <><h5>Источники расходятся</h5><ul>{selected.card_payload.contradictions.map((item, index) => <li key={`${item.kind}-${index}`}>{factLabel(item.kind)}: {item.values.map(display).join(" / ")}</li>)}</ul></>}
                  {selected.card_payload.uncertain_evidence.length > 0 && <><h5>Привязка не подтверждена</h5><ul>{selected.card_payload.uncertain_evidence.map((item) => <li key={item.evidence_id}>{factLabel(item.kind)}: источник не включён в подтверждённые факты.</li>)}</ul></>}
                  {selected.card_payload.information_gaps.length > 0 && <><h5>Пробелы в записи</h5><ul>{selected.card_payload.information_gaps.map((gap) => <li key={gap}>{gapLabel(gap, products)}</li>)}</ul></>}
                </details>
                <CardFeedbackForm cardId={selected.card_id} role={role} feedback={selected.feedback} />
              </article>
            )}
          </div>
        </>
      )}
      {selected && editOpen && (
        <CompanyEditModal
          card={selected}
          snapshotId={snapshotId}
          onClose={() => setEditOpen(false)}
          onSaved={(created, sourceClientId) => {
            setEditOpen(false);
            onCompanyUpdated?.(created, sourceClientId);
          }}
        />
      )}
    </section>
  );
}
