import { useEffect, useState } from "react";
import { createCardRun, fetchCard, type CardRun, type EvidenceCard } from "../../api/cards";
import type { DemoRole } from "../coverage/DemoRoleSwitcher";
import { CardFeedbackForm } from "./CardFeedbackForm";
import { AIResult } from "./AIResult";
import { recordInteraction } from "../journal/interactionEvents";

const STATUS_LABELS = {
  consider: "Есть основание для изучения",
  caution: "Нужна проверка",
  insufficient_data: "Недостаточно данных",
} as const;
const PRODUCT_LABELS = {
  present: "Есть",
  absent: "Не обнаружен",
  disconnected: "Отключён",
  unknown: "Неизвестно",
} as const;

function display(value: unknown) {
  if (value === null || value === undefined || value === "") return "Не указано";
  return typeof value === "string" || typeof value === "number" ? String(value) : JSON.stringify(value);
}

function EvidenceSource({ evidence }: { evidence: EvidenceCard["card_payload"]["verified_sources"][number] }) {
  const href = evidence.locator?.match(/^https?:\/\//) ? evidence.locator : null;
  return (
    <figure className="evidence-source">
      <blockquote>{evidence.exact_excerpt}</blockquote>
      <figcaption>
        Источник: {evidence.source_name}
        {href ? <> · <a href={href} target="_blank" rel="noreferrer">открыть источник</a></> : evidence.locator ? ` · ${evidence.locator}` : ""}
        {evidence.as_of_date ? ` · дата факта ${evidence.as_of_date}` : " · дата факта не указана"}
        {evidence.observed_at ? ` · наблюдалось ${new Date(evidence.observed_at).toLocaleString("ru-RU")}` : ""}
      </figcaption>
    </figure>
  );
}

export function EvidenceCardPanel({
  snapshotId,
  filters,
  role,
}: {
  snapshotId: string;
  filters: Record<string, unknown>;
  role: DemoRole;
}) {
  const [run, setRun] = useState<CardRun | null>(null);
  const [selected, setSelected] = useState<EvidenceCard | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    setRun(null);
    setSelected(null);
  }, [snapshotId, filters]);

  async function generate() {
    setLoading(true);
    setError("");
    try {
      const result = await createCardRun(snapshotId, filters, role);
      setRun(result);
      const first = result.cards[0];
      setSelected(first ? await fetchCard(first.card_id) : null);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Не удалось подготовить карточки");
    } finally {
      setLoading(false);
    }
  }

  async function openCard(cardId: string) {
    setError("");
    try {
      setSelected(await fetchCard(cardId));
      recordInteraction("cards.opened", { demoRole: role, snapshotId, resourceId: cardId });
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Не удалось открыть карточку");
    }
  }

  return (
    <section className="workspace-card evidence-card-panel" aria-labelledby="evidence-cards-title">
      <div className="section-heading">
        <div><p className="eyebrow">Только синтетические данные</p><h2 id="evidence-cards-title">Карточки оснований</h2></div>
        <button className="button button-primary" type="button" onClick={() => void generate()} disabled={!snapshotId || loading}>
          {loading ? "Формирую…" : "Сформировать карточки"}
        </button>
      </div>
      <p className="field-hint">Карточки создаются для клиентов без подтверждённого наличия ДМС. Состояние продукта и оценка достаточности свидетельств показаны отдельно.</p>
      {error && <p role="alert" className="notice notice-error">{error}</p>}
      {run && (
        <>
          <p className="field-hint">Срез {run.snapshot_versions[0]?.snapshot_date}, версия {run.snapshot_versions[0]?.version} · карточек {run.card_count} · пропущено с подтверждённым ДМС: {run.skipped_present}</p>
          <div className="evidence-card-layout">
            <nav className="evidence-card-list" aria-label="Карточки клиентов">
              {run.cards.map((card) => (
                <button className="evidence-card-choice" type="button" key={card.card_id} onClick={() => void openCard(card.card_id)} aria-current={selected?.card_id === card.card_id ? "true" : undefined}>
                  <strong>{card.display_name}</strong><span>{card.source_client_id}</span>
                  <small>{STATUS_LABELS[card.card_status]} · ДМС: {PRODUCT_LABELS[card.product_state]}</small>
                </button>
              ))}
            </nav>
            {selected && (
              <article className="evidence-card-detail" aria-labelledby="evidence-card-name">
                <div className="section-heading">
                  <div><p className="eyebrow">{selected.source_client_id} · синтетический клиент</p><h3 id="evidence-card-name">{selected.display_name}</h3></div>
                  <span className={`card-status status-${selected.card_status}`}>{STATUS_LABELS[selected.card_status]}</span>
                </div>
                <dl className="card-facts-grid">
                  <div><dt>Состояние ДМС</dt><dd>{PRODUCT_LABELS[selected.card_payload.product_state]}</dd></div>
                  <div><dt>Статус карточки</dt><dd>{STATUS_LABELS[selected.card_status]}</dd></div>
                  <div><dt>Продукт</dt><dd>{selected.card_payload.product.name}</dd></div>
                  <div><dt>Версия правил</dt><dd>{selected.card_payload.rules_version}</dd></div>
                </dl>
                <p className="field-hint">{selected.card_payload.status_reason} {selected.card_payload.product.description}</p>
                <h4>Проверенные факты</h4>
                {selected.card_payload.facts.length ? selected.card_payload.facts.map((fact, index) => (
                  <section className="card-fact" key={`${fact.kind}-${index}`}>
                    <h5>{fact.kind}: {fact.values.map(display).join(", ")}</h5>
                    {fact.evidence.map((item) => <EvidenceSource key={item.evidence_id} evidence={item} />)}
                  </section>
                )) : <p>Подтверждённых связанных фактов нет.</p>}
                <AIResult result={selected.card_payload.ai_result} />
                {selected.card_payload.contradictions.length > 0 && <><h4>Противоречия</h4><ul>{selected.card_payload.contradictions.map((item, index) => <li key={`${item.kind}-${index}`}>{item.kind}: {item.values.map(display).join(" / ")}</li>)}</ul></>}
                {selected.card_payload.uncertain_evidence.length > 0 && <><h4>Неподтверждённые сведения</h4><ul>{selected.card_payload.uncertain_evidence.map((item) => <li key={item.evidence_id}>{item.kind}: привязка не подтверждена; в факты карточки не включено.</li>)}</ul></>}
                {selected.card_payload.information_gaps.length > 0 && <><h4>Пробелы в данных</h4><ul>{selected.card_payload.information_gaps.map((gap) => <li key={gap}>{gap}</li>)}</ul></>}
                {selected.card_payload.questions.length > 0 && <><h4>Вопросы для проверки</h4><ul>{selected.card_payload.questions.map((question) => <li key={question}>{question}</li>)}</ul></>}
                <CardFeedbackForm key={selected.card_id} cardId={selected.card_id} role={role} />
              </article>
            )}
          </div>
        </>
      )}
    </section>
  );
}
