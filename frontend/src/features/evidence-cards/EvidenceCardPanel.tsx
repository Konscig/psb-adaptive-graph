import { useEffect, useMemo, useRef, useState } from "react";
import { createCardRun, fetchCard, type CardRun, type EvidenceCard, type ProductState } from "../../api/cards";
import type { DemoRole } from "../coverage/DemoRoleSwitcher";
import { CardFeedbackForm } from "./CardFeedbackForm";
import { CompanyAgentPanel } from "./CompanyAgentPanel";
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
}: {
  snapshotId: string;
  filters: Record<string, unknown>;
  role: DemoRole;
  focusClientId?: string | null;
}) {
  const [run, setRun] = useState<CardRun | null>(null);
  const [selected, setSelected] = useState<EvidenceCard | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const requestSeq = useRef(0);
  const listRef = useRef<HTMLElement | null>(null);
  const filterKey = useMemo(() => JSON.stringify(filters), [filters]);

  useEffect(() => {
    requestSeq.current += 1;
    setRun(null);
    setSelected(null);
    setLoading(false);
    setError("");
  }, [snapshotId, filterKey]);

  async function generate(focusId: string | null = focusClientId) {
    const requestId = ++requestSeq.current;
    setLoading(true); setError("");
    try {
      const result = await createCardRun(snapshotId, filters, role);
      if (requestId !== requestSeq.current) return;
      const target = (focusId ? result.cards.find((card) => card.source_client_id === focusId) : null) ?? result.cards[0];
      const targetCard = target ? await fetchCard(target.card_id) : null;
      if (requestId !== requestSeq.current) return;
      setRun(result);
      setSelected(targetCard);
    } catch (reason) {
      if (requestId === requestSeq.current) {
        setError(reason instanceof Error ? reason.message : "Не удалось подготовить карточки");
      }
    } finally {
      if (requestId === requestSeq.current) setLoading(false);
    }
  }

  useEffect(() => {
    if (!focusClientId || !snapshotId) return;
    void generate(focusClientId);
  }, [focusClientId, snapshotId, filterKey]);

  useEffect(() => {
    if (!selected || !run) return;
    const list = listRef.current;
    const button = list?.querySelector<HTMLElement>(`[data-card-id="${selected.card_id}"]`);
    if (!list || !button) return;
    const scrollToSelected = () => {
      const listRect = list.getBoundingClientRect();
      const buttonRect = button.getBoundingClientRect();
      const margin = 8;
      if (listRect.height <= 0) return;
      if (buttonRect.top < listRect.top + margin) {
        list.scrollTop -= listRect.top + margin - buttonRect.top;
      } else if (buttonRect.bottom > listRect.bottom - margin) {
        list.scrollTop += buttonRect.bottom - listRect.bottom + margin;
      }
    };
    if (typeof requestAnimationFrame === "function") {
      const frame = requestAnimationFrame(scrollToSelected);
      return () => cancelAnimationFrame(frame);
    }
    scrollToSelected();
  }, [selected?.card_id, run?.run_id]);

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

  return (
    <section className="workspace-card evidence-card-panel redesigned-evidence-panel" aria-labelledby="evidence-cards-title">
      <div className="section-heading">
        <div><p className="eyebrow">Текущий срез · выбранные продукты</p><h2 id="evidence-cards-title">Карточки компаний и оснований</h2></div>
        <button className="button button-primary" type="button" onClick={() => void generate()} disabled={!snapshotId || loading}>
          {loading ? "Собираю карточки…" : "Показать компании"}
        </button>
      </div>
      <p className="field-hint">Выберите компанию: её данные, подтверждённые факты и короткий вывод агента находятся в одной карточке.</p>
      {error && <p role="alert" className="notice notice-error">{error}</p>}
      {run && (
        <>
          <p className="field-hint">Срез {run.snapshot_versions[0]?.snapshot_date}, версия {run.snapshot_versions[0]?.version} · компаний: {run.card_count}</p>
          <div className="evidence-card-layout">
            <nav ref={listRef} className="evidence-card-list" aria-label="Компании в выбранном срезе">
              {run.cards.map((card) => (
                <button className="evidence-card-choice" type="button" key={card.card_id} data-card-id={card.card_id} onClick={() => void openCard(card.card_id)} aria-current={selected?.card_id === card.card_id ? "true" : undefined}>
                  <strong>{card.display_name}</strong><span>{card.source_client_id}</span>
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
                  <span className="card-source-version">Срез {selected.card_payload.snapshot_date} · v{selected.card_payload.snapshot_version}</span>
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
                <CompanyAgentPanel cardId={selected.card_id} initial={selected.card_payload.agent_analysis} />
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
    </section>
  );
}
