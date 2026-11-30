import { useEffect, useState } from "react";
import {
  loadPublicOrganization,
  loadPublicOrganizations,
  type PublicFact,
  type PublicOrganization,
  type PublicOrganizationDetail,
} from "../../api/publicOrganizations";
import type { DemoRole } from "../coverage/DemoRoleSwitcher";
import { recordInteraction } from "../journal/interactionEvents";

const GAP_LABELS: Record<string, string> = {
  bank_client_status: "Статус клиента Банка",
  dms_status: "Наличие ДМС",
  ns_status: "Наличие НС",
};

const FACT_LABELS: Record<string, string> = {
  average_employee_count: "Среднесписочная численность",
  possible_name_match: "Совпадение только по названию",
};

function formatFactValue(fact: PublicFact): string {
  const value = fact.fact_value;
  if (typeof value.value === "number") return `${value.value} ${String(value.unit ?? "")}`.trim();
  if (typeof value.candidate_name === "string") return value.candidate_name;
  return JSON.stringify(value);
}

function Provenance({ fact }: { fact: PublicFact }) {
  return (
    <dl className="public-provenance">
      <div><dt>Источник</dt><dd>{fact.source.source_name}</dd></div>
      <div><dt>URL источника</dt><dd><code>{fact.source.canonical_url ?? "не указан"}</code></dd></div>
      <div><dt>Период данных</dt><dd>{fact.reporting_period ?? fact.as_of_date ?? "не указан"}</dd></div>
      <div><dt>Дата получения</dt><dd>{fact.observed_at ? new Date(fact.observed_at).toLocaleDateString("ru-RU", { timeZone: "UTC" }) : "не указана"}</dd></div>
      <div><dt>Локатор</dt><dd><code>{fact.locator ?? "не указан"}</code></dd></div>
      <div><dt>Хеш фрагмента</dt><dd><code>{fact.excerpt_sha256}</code></dd></div>
      {fact.source.checked_usage_terms && <div><dt>Условия использования</dt><dd>{fact.source.checked_usage_terms.summary} Проверено {fact.source.checked_usage_terms.checked_on}.</dd></div>}
    </dl>
  );
}

function FactCard({ fact, uncertain = false }: { fact: PublicFact; uncertain?: boolean }) {
  return (
    <article className={`public-fact${uncertain ? " public-fact-uncertain" : ""}`}>
      <div className="section-heading">
        <h4>{FACT_LABELS[fact.fact_kind] ?? fact.fact_kind}</h4>
        <span className={`public-link-status${uncertain ? " is-uncertain" : ""}`}>{uncertain ? "НЕ ПОДТВЕРЖДЕНО" : "ПОДТВЕРЖДЕНО ПО ИНН"}</span>
      </div>
      <p className="public-fact-value">{formatFactValue(fact)}</p>
      {fact.link_basis && <p className="field-hint">{fact.link_basis}</p>}
      <details>
        <summary>Точный фрагмент источника</summary>
        <pre className="public-excerpt">{fact.exact_excerpt}</pre>
      </details>
      <Provenance fact={fact} />
    </article>
  );
}

export function PublicOrganizationsPage({ demoRole }: { demoRole: DemoRole }) {
  const [organizations, setOrganizations] = useState<PublicOrganization[]>([]);
  const [selected, setSelected] = useState<PublicOrganizationDetail | null>(null);
  const [loadingList, setLoadingList] = useState(true);
  const [loadingDetail, setLoadingDetail] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;
    void loadPublicOrganizations()
      .then((result) => { if (active) setOrganizations(result.items); })
      .catch((reason: unknown) => { if (active) setError(reason instanceof Error ? reason.message : "Список недоступен"); })
      .finally(() => { if (active) setLoadingList(false); });
    return () => { active = false; };
  }, []);

  async function openOrganization(organization: PublicOrganization) {
    setLoadingDetail(true);
    setError("");
    try {
      const detail = await loadPublicOrganization(organization.organization_id);
      setSelected(detail);
      recordInteraction("public.organization_opened", {
        demoRole,
        dataMode: "public",
        resourceId: organization.organization_id,
      });
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Сведения недоступны");
    } finally {
      setLoadingDetail(false);
    }
  }

  return (
    <section className="workspace-card public-organizations-page" aria-labelledby="public-organizations-title">
      <div className="section-heading">
        <div>
          <p className="eyebrow">Отдельный локальный набор · открытые источники</p>
          <h2 id="public-organizations-title">Публичные факты об организациях</h2>
        </div>
        <span className="data-badge">РЕЖИМ PUBLIC · ТОЛЬКО ЧТЕНИЕ</span>
      </div>
      <p className="field-hint">Сведения подготовлены заранее и читаются из локального набора. Живое обновление отключено. Публичная организация не связывается с клиентским портфелем.</p>
      {error && <p role="alert" className="notice notice-error">{error}</p>}
      <div className="public-organization-layout">
        <nav aria-label="Список публичных организаций" className="public-organization-list">
          {loadingList && <p className="empty-state">Загрузка локального списка…</p>}
          {!loadingList && organizations.length === 0 && !error && <p className="empty-state">В локальном наборе пока нет организаций.</p>}
          {organizations.map((organization) => (
            <button
              type="button"
              className="public-organization-choice"
              key={organization.organization_id}
              aria-current={selected?.organization_id === organization.organization_id ? "true" : undefined}
              onClick={() => void openOrganization(organization)}
            >
              <strong>{organization.legal_name}</strong>
              <span>ИНН {organization.inn}</span>
              <small>Статус клиента, ДМС и НС: неизвестно</small>
            </button>
          ))}
        </nav>
        {loadingDetail && <p role="status" className="empty-state">Открываем локальные сведения…</p>}
        {selected && !loadingDetail && (
          <article className="public-organization-detail" aria-label={`Организация ${selected.inn}`}>
            <div className="public-organization-title">
              <p className="eyebrow">Юридическое лицо</p>
              <h3>{selected.legal_name}</h3>
              <p>ИНН <strong>{selected.inn}</strong></p>
              <p>ОГРН: {selected.ogrn ?? "неизвестно"} · Регион: {selected.region} · Статус реестра: {selected.registry_status}</p>
            </div>
            <dl className="public-status-grid">
              <div><dt>Клиент Банка</dt><dd>Неизвестно</dd></div>
              <div><dt>ДМС</dt><dd>Неизвестно</dd></div>
              <div><dt>НС</dt><dd>Неизвестно</dd></div>
            </dl>
            <section aria-labelledby="verified-facts-title">
              <h3 id="verified-facts-title">Подтверждённые факты</h3>
              {selected.verified_facts.length ? selected.verified_facts.map((fact) => <FactCard key={fact.public_evidence_id} fact={fact} />) : <p className="empty-state">Подтверждённых фактов нет.</p>}
            </section>
            <section aria-labelledby="uncertain-facts-title">
              <h3 id="uncertain-facts-title">Неоднозначные сведения</h3>
              <p className="notice notice-warning">Эти сведения не считаются подтверждёнными фактами об выбранном юридическом лице.</p>
              {selected.uncertain_material.length ? selected.uncertain_material.map((fact) => <FactCard key={fact.public_evidence_id} fact={fact} uncertain />) : <p className="empty-state">Неоднозначных сведений нет.</p>}
            </section>
            <section aria-labelledby="public-gaps-title">
              <h3 id="public-gaps-title">Пробелы в данных</h3>
              <ul className="public-gaps">{selected.gaps.map((gap) => <li key={gap}>{GAP_LABELS[gap] ?? gap}: неизвестно</li>)}</ul>
            </section>
          </article>
        )}
      </div>
    </section>
  );
}
