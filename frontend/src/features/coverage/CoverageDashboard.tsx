import { useEffect, useMemo, useRef, useState } from "react";
import {
  fetchCoverageGraph,
  fetchSnapshotFacets,
  type CoverageGraphResponse,
  type ProductState,
  type ProductSummary,
  type SnapshotFacets,
} from "../../api/coverage";
import { listSnapshots, type Snapshot } from "../../api/imports";
import type { DemoRole } from "./DemoRoleSwitcher";
import { CoverageGraph } from "./graph/CoverageGraph";
import { EvidenceCardPanel } from "../evidence-cards/EvidenceCardPanel";
import { ExportDialog } from "../exports/ExportDialog";
import { ImportWorkflow } from "../import/ImportWorkflow";
import { SnapshotDeltaPanel } from "../import/SnapshotDeltaPanel";
import { SnapshotRevisionPanel } from "../import/SnapshotRevisionPanel";
import { recordInteraction } from "../journal/interactionEvents";

export type DashboardSection = "overview" | "graph" | "cards" | "history" | "export" | "import";

const EMPTY_FACETS: SnapshotFacets = {
  region: [], regional_centers: [], segment: [], city: [], activity_type: [], context_products: [], products: [],
};
const DEFAULT_PRODUCTS = ["BANK-CONTEXT-SETTLEMENT", "NBS-DMS"];
const PRODUCT_STATE_LABELS: Record<ProductState, string> = {
  present: "Есть",
  absent: "Не подключён",
  disconnected: "Отключён",
  unknown: "Статус не указан",
  not_observed: "Нет записи",
};

function ProductDetailsDialog({
  product,
  catalogItem,
  graph,
  snapshotDate,
  onClose,
  onOpenCompany,
}: {
  product: ProductSummary;
  catalogItem: SnapshotFacets["products"][number] | undefined;
  graph: CoverageGraphResponse;
  snapshotDate: string | undefined;
  onClose: () => void;
  onOpenCompany?: (sourceClientId: string) => void;
}) {
  useEffect(() => {
    function closeOnEscape(event: KeyboardEvent) {
      if (event.key === "Escape") onClose();
    }
    window.addEventListener("keydown", closeOnEscape);
    return () => window.removeEventListener("keydown", closeOnEscape);
  }, [onClose]);

  const states: ProductState[] = ["present", "absent", "disconnected", "unknown", "not_observed"];
  const examplesByState = Object.fromEntries(states.map((state) => [state, graph.nodes
    .filter((node) => node.type === "client")
    .flatMap((node) => {
      const stateForProduct = node.product_states?.find((item) => item.code === product.code);
      return stateForProduct?.state === state ? [{ name: node.label, id: node.source_client_id ?? "" }] : [];
    })
    .slice(0, 5)])) as Record<ProductState, Array<{ name: string; id: string }>>;

  return (
    <div className="product-dialog-backdrop" onMouseDown={(event) => { if (event.target === event.currentTarget) onClose(); }}>
      <section className="product-details-dialog" role="dialog" aria-modal="true" aria-labelledby="product-details-title">
        <header>
          <div>
            <p className="eyebrow">{product.kind === "bank" ? "БАНКОВСКИЙ ПРОДУКТ" : "НЕБАНКОВСКИЙ ПРОДУКТ"} · {product.category ?? "Продукт"}</p>
            <h2 id="product-details-title">{product.label}</h2>
          </div>
          <button type="button" className="product-dialog-close" onClick={onClose} aria-label="Закрыть сведения о продукте">×</button>
        </header>
        <div className="product-dialog-guide">
          <section><h3>Что это за продукт</h3><p>{catalogItem?.description ?? "Описание продукта ожидает заполнения."}</p></section>
          <section><h3>Что спросить у клиента</h3><p>{catalogItem?.qualification_question ?? "Уточнить задачу клиента и условия продукта."}</p></section>
          <small>{catalogItem?.terms_status ?? "Условия продукта требуют подтверждения."}</small>
        </div>
        <details className="product-dialog-technical">
          <summary>Технические детали</summary>
          <dl className="product-dialog-meta">
            <div><dt>Код</dt><dd>{product.code}</dd></div>
            <div><dt>Срез</dt><dd>{snapshotDate ?? "—"}</dd></div>
            <div><dt>Источник в схеме</dt><dd>{catalogItem?.source_cell ? `schema.xlsx · ${catalogItem.source_cell}` : "Не указан"}</dd></div>
            <div><dt>Исходное название</dt><dd>{catalogItem?.source_label ?? product.label}</dd></div>
          </dl>
        </details>
        <div className="product-dialog-total">
          <strong>{product.total}</strong><span>компаний в текущей выборке</span>
          <small>{product.known_count} со статусом в срезе{product.share !== null ? ` · ${Math.round(product.share * 100)}% из них имеют продукт` : ""}</small>
        </div>
        <div className="product-dialog-states">
          {states.map((state) => (
            <section key={state} className={`product-dialog-state state-${state.replace("_", "-")}`}>
              <div><strong>{product[state]}</strong><span>{PRODUCT_STATE_LABELS[state]}</span></div>
              {graph.aggregated ? <small>Примеры компаний скрыты для крупной выборки. Сузьте фильтры, чтобы увидеть компании.</small> : examplesByState[state].length ? <ul>{examplesByState[state].map((client) => <li key={`${client.id}-${client.name}`}>{onOpenCompany ? <button type="button" className="company-link-button" onClick={() => { onClose(); onOpenCompany(client.id); }}><strong>{client.name}</strong><small>{client.id}</small></button> : <>{client.name}<small>{client.id}</small></>}</li>)}</ul> : <small>Компаний в этой группе нет</small>}
              {examplesByState[state].length === 5 && <small>Показаны первые 5 компаний.</small>}
            </section>
          ))}
        </div>
        <p className="product-dialog-note">«Не подключён» — в записи стоит «нет»; «Статус не указан» — запись есть без значения; «Нет записи» — продукт не упомянут в срезе. Последние два случая требуют проверки. Нажмите на компанию, чтобы открыть её карточку.</p>
      </section>
    </div>
  );
}

function ProductPicker({
  products,
  selected,
  onChange,
}: {
  products: SnapshotFacets["products"];
  selected: string[];
  onChange: (codes: string[]) => void;
}) {
  const [query, setQuery] = useState("");
  const groups = [
    { kind: "bank", title: "Банковские продукты" },
    { kind: "nbs", title: "Небанковские продукты" },
  ] as const;
  const filtered = (kind: "bank" | "nbs") => products.filter((item) =>
    item.kind === kind && `${item.name} ${item.category ?? ""}`.toLocaleLowerCase("ru-RU").includes(query.toLocaleLowerCase("ru-RU")),
  );
  const toggle = (code: string) => onChange(selected.includes(code) ? selected.filter((item) => item !== code) : [...selected, code]);

  return (
    <details className="product-picker">
      <summary>
        <span><strong>Продукты в срезе</strong><small>Выбери продукты, которые нужно сравнить у компаний</small></span>
        <span className="product-picker-count">{selected.length} выбрано <i aria-hidden="true">⌄</i></span>
      </summary>
      <div className="product-picker-popover">
        <div className="product-picker-tools">
          <label className="product-search"><span className="sr-only">Найти продукт</span><input value={query} onChange={(event) => setQuery(event.currentTarget.value)} placeholder="Найти продукт…" type="search" /></label>
          <button type="button" className="button button-quiet" onClick={() => onChange(products.map((item) => item.code))}>Выбрать все</button>
          <button type="button" className="button button-quiet" onClick={() => onChange([])}>Очистить</button>
        </div>
        <div className="product-picker-groups">
          {groups.map((group) => {
            const items = filtered(group.kind);
            return (
              <section key={group.kind} className="product-picker-group" aria-label={group.title}>
                <h3>{group.title}<span>{products.filter((item) => item.kind === group.kind).length}</span></h3>
                {items.map((item) => (
                  <label key={item.code} className="product-option">
                    <input type="checkbox" checked={selected.includes(item.code)} onChange={() => toggle(item.code)} />
                    <span><strong>{item.name}</strong><small>{item.category}</small></span>
                    <small className="product-option-data">{item.observed_count ? `${item.observed_count} записей в срезе` : "записей в срезе нет"}</small>
                  </label>
                ))}
                {items.length === 0 && <p className="field-hint">Совпадений нет.</p>}
              </section>
            );
          })}
        </div>
      </div>
    </details>
  );
}

export function CoverageDashboard({
  role = "analysis",
  section = "overview",
  onNavigate,
}: {
  role?: DemoRole;
  section?: DashboardSection;
  onNavigate?: (section: DashboardSection) => void;
}) {
  const lastLoggedFilterHash = useRef<string | null>(null);
  const initializedProducts = useRef(false);
  const [snapshots, setSnapshots] = useState<Snapshot[]>([]);
  const [selectedSnapshotId, setSelectedSnapshotId] = useState("");
  const [facets, setFacets] = useState<SnapshotFacets>(EMPTY_FACETS);
  const [graph, setGraph] = useState<CoverageGraphResponse | null>(null);
  const [selectedProducts, setSelectedProducts] = useState<string[]>([]);
  const [region, setRegion] = useState("");
  const [segment, setSegment] = useState("");
  const [activityType, setActivityType] = useState("");
  const [isActive, setIsActive] = useState("");
  const [search, setSearch] = useState("");
  const [highlightedClientId, setHighlightedClientId] = useState<string | null>(null);
  const [activeProductCode, setActiveProductCode] = useState<string | null>(null);
  const [searchCount, setSearchCount] = useState<number | null>(null);
  const [focusClientId, setFocusClientId] = useState<string | null>(null);
  const [loadingSnapshots, setLoadingSnapshots] = useState(true);
  const [snapshotRefresh, setSnapshotRefresh] = useState(0);
  const [loadingGraph, setLoadingGraph] = useState(false);
  const [error, setError] = useState("");

  const selectedSnapshot = snapshots.find((item) => item.snapshot_id === selectedSnapshotId) ?? null;
  const regionOptions = facets.regional_centers.length ? facets.regional_centers : facets.region;
  const cardFilters = useMemo<Record<string, unknown>>(() => ({
    product_codes: [...selectedProducts].sort(),
    ...(region ? { regional_centers: [region] } : {}),
    ...(segment ? { segments: [segment] } : {}),
    ...(activityType ? { activity_types: [activityType] } : {}),
    ...(isActive ? { is_active: isActive === "true" } : {}),
  }), [selectedProducts, region, segment, activityType, isActive]);
  const activeFilterSummary = useMemo(() => [
    selectedProducts.length ? `${selectedProducts.length} продуктов: ${selectedProducts.map((code) => facets.products.find((item) => item.code === code)?.name ?? code).slice(0, 5).join(", ")}${selectedProducts.length > 5 ? ` и ещё ${selectedProducts.length - 5}` : ""}` : "",
    region ? `Центр: ${region}` : "",
    segment ? `Сегмент: ${segment}` : "",
    activityType ? `Вид деятельности: ${activityType}` : "",
    isActive ? `Клиенты: ${isActive === "true" ? "активные" : "неактивные"}` : "",
  ].filter(Boolean), [selectedProducts, facets.products, region, segment, activityType, isActive]);

  useEffect(() => {
    let active = true;
    setLoadingSnapshots(true);
    void listSnapshots(false)
      .then((response) => {
        if (!active) return;
        setSnapshots(response.items);
        const preferred = response.items.find((snapshot) => snapshot.snapshot_id === selectedSnapshotId);
        const nextId = preferred?.snapshot_id ?? response.items[0]?.snapshot_id ?? "";
        if (nextId) setSelectedSnapshotId(nextId);
      })
      .catch((reason: unknown) => { if (active) setError(reason instanceof Error ? reason.message : "Не удалось загрузить версии срезов"); })
      .finally(() => { if (active) setLoadingSnapshots(false); });
    return () => { active = false; };
  }, [snapshotRefresh]);

  useEffect(() => {
    if (!selectedSnapshotId) return;
    let active = true;
    void fetchSnapshotFacets(selectedSnapshotId)
      .then((snapshot) => {
        if (!active) return;
        const nextFacets = snapshot.facets;
        setFacets(nextFacets);
        setSelectedProducts((current) => {
          const available = new Set(nextFacets.products.map((item) => item.code));
          if (!initializedProducts.current) {
            initializedProducts.current = true;
            return DEFAULT_PRODUCTS.filter((code) => available.has(code));
          }
          return current.filter((code) => available.has(code));
        });
      })
      .catch((reason: unknown) => { if (active) setError(reason instanceof Error ? reason.message : "Не удалось загрузить каталог продуктов"); });
    return () => { active = false; };
  }, [selectedSnapshotId]);

  useEffect(() => {
    if (!selectedSnapshotId || selectedProducts.length === 0) {
      setGraph(null);
      return;
    }
    let active = true;
    const query = search.trim();
    const params = new URLSearchParams({ snapshot_id: selectedSnapshotId, level: "clients", group_by: "regional_center" });
    selectedProducts.forEach((code) => params.append("product_code", code));
    if (region) params.append("region", region);
    if (segment) params.append("segment", segment);
    if (activityType) params.append("activity_type", activityType);
    if (isActive) params.append("is_active", isActive);
    if (query) params.append("q", query);
    setLoadingGraph(true);
    setError("");
    const timeout = window.setTimeout(() => {
      void fetchCoverageGraph(params)
        .then((response) => {
          if (!active) return;
          setGraph(response);
          const clients = response.nodes.filter((node) => node.type === "client");
          if (query) {
            setSearchCount(clients.length);
            setHighlightedClientId(clients[0]?.source_client_id ?? null);
          } else {
            setSearchCount(null);
            setHighlightedClientId(null);
          }
        })
        .catch((reason: unknown) => { if (active) setError(reason instanceof Error ? reason.message : "Не удалось загрузить срез"); })
        .finally(() => { if (active) setLoadingGraph(false); });
    }, query ? 180 : 0);
    return () => { active = false; window.clearTimeout(timeout); };
  }, [selectedSnapshotId, selectedProducts, region, segment, activityType, isActive, search]);

  useEffect(() => {
    if (!graph?.filters_hash) return;
    if (lastLoggedFilterHash.current === null) { lastLoggedFilterHash.current = graph.filters_hash; return; }
    if (lastLoggedFilterHash.current === graph.filters_hash) return;
    lastLoggedFilterHash.current = graph.filters_hash;
    recordInteraction("ui.filters_changed", { demoRole: role, snapshotId: selectedSnapshotId, filtersHash: graph.filters_hash });
  }, [graph?.filters_hash, role, selectedSnapshotId]);

  function clearFilters() {
    setRegion(""); setSegment(""); setActivityType(""); setIsActive(""); setSearch("");
  }

  function openCompany(sourceClientId: string) {
    setFocusClientId(sourceClientId);
    onNavigate?.("cards");
  }

  function onSnapshotCreated(snapshot: Snapshot) {
    setSelectedSnapshotId(snapshot.snapshot_id);
    lastLoggedFilterHash.current = null;
    setSnapshotRefresh((current) => current + 1);
  }

  return (
    <section className={`coverage-dashboard redesigned-dashboard${section === "cards" ? " cards-view" : ""}`} aria-labelledby="coverage-title">
      {section !== "history" && section !== "import" && (
        <>
          <div className="dashboard-controls">
            <label className="field snapshot-field" htmlFor="coverage-snapshot">
              <span>Срез данных</span>
              <select id="coverage-snapshot" value={selectedSnapshotId} onChange={(event) => {
                const nextId = event.currentTarget.value;
                const next = snapshots.find((snapshot) => snapshot.snapshot_id === nextId);
                if (next) recordInteraction("ui.snapshot_selected", { demoRole: role, snapshotId: next.snapshot_id, snapshotVersion: next.version });
                setSelectedSnapshotId(nextId); setActiveProductCode(null); clearFilters();
              }} disabled={loadingSnapshots || snapshots.length === 0}>
                {snapshots.map((snapshot) => <option key={snapshot.snapshot_id} value={snapshot.snapshot_id}>{snapshot.snapshot_date} · v{snapshot.version}</option>)}
              </select>
            </label>
            {selectedSnapshot && <span className="snapshot-selection">Срез от {selectedSnapshot.snapshot_date} · версия {selectedSnapshot.version}</span>}
          </div>
          <ProductPicker products={facets.products} selected={selectedProducts} onChange={setSelectedProducts} />
          <fieldset className="portfolio-filters">
            <legend>Сузить список компаний</legend>
            <div className="filter-grid">
              <label className="field"><span>Региональный центр</span><select value={region} onChange={(event) => setRegion(event.currentTarget.value)}><option value="">Все</option>{regionOptions.map((value) => <option key={value}>{value}</option>)}</select></label>
              <label className="field"><span>Сегмент</span><select value={segment} onChange={(event) => setSegment(event.currentTarget.value)}><option value="">Все</option>{facets.segment.map((value) => <option key={value}>{value}</option>)}</select></label>
              <label className="field"><span>Вид деятельности</span><select value={activityType} onChange={(event) => setActivityType(event.currentTarget.value)}><option value="">Все</option>{facets.activity_type.map((value) => <option key={value}>{value}</option>)}</select></label>
              <label className="field"><span>Активность клиента</span><select value={isActive} onChange={(event) => setIsActive(event.currentTarget.value)}><option value="">Любая</option><option value="true">Активный</option><option value="false">Не активный</option></select></label>
              {section === "graph" && <label className="field company-search"><span>Найти компанию</span><input type="search" value={search} onChange={(event) => setSearch(event.currentTarget.value)} placeholder="Название, ИНН или ID — регистр не важен" /></label>}
              <button type="button" className="button button-quiet clear-filters" onClick={clearFilters}>Сбросить фильтры</button>
            </div>
          </fieldset>
        </>
      )}

      {error && <p className="notice notice-error" role="alert">{error}</p>}
      {searchCount !== null && section === "graph" && <p className="field-hint search-result" role="status">Найдено компаний: {searchCount}. На графе показаны только совпадения{searchCount ? ` · первая: ${highlightedClientId ?? ""}` : ""}.</p>}
      {loadingGraph && <p role="status" className="field-hint">Обновляю данные выбранных компаний…</p>}
      {!loadingSnapshots && snapshots.length === 0 && section !== "import" && section !== "history" && <p className="empty-state">Срезов пока нет. Откройте «Загрузить срез», чтобы добавить файл.</p>}
      {selectedProducts.length === 0 && section !== "history" && section !== "import" && <p className="empty-state">Выбери хотя бы один продукт в фильтре «Продукты в срезе».</p>}

      {section === "overview" && graph && (
        <section className="portfolio-overview" aria-labelledby="coverage-title">
          <div className="section-heading compact-heading"><div><p className="eyebrow">{selectedSnapshot?.snapshot_date} · версия {selectedSnapshot?.version}</p><h2 id="coverage-title">Что известно по выбранным продуктам</h2></div><div className="portfolio-heading-actions"><span className="portfolio-company-count">{graph.product_summaries[0]?.total ?? graph.nodes.filter((node) => node.type === "client").length} компаний</span><button type="button" className="button button-primary" onClick={() => onNavigate?.("graph")}>Открыть граф →</button></div></div>
          <p className="portfolio-explainer">«Не подключён» — в записи стоит «нет»; «Статус не указан» — запись есть без значения; «Нет записи» — продукт не упомянут в срезе. Последние два случая требуют проверки.</p>
          <div className="product-summary-grid">
            {graph.product_summaries.map((item) => (
              <button type="button" className="product-summary-card" key={item.code} onClick={() => setActiveProductCode(item.code)} aria-label={`Подробная информация: ${item.label}`}>
                <span className="eyebrow">{item.kind === "bank" ? "БАНКОВСКИЙ" : "НЕБАНКОВСКИЙ"} · {item.category ?? "Продукт"}</span>
                <span className="product-summary-name">{item.label}</span>
                <span className="product-summary-main"><strong>{item.present}</strong><span>подключён по данным среза</span></span>
                <span className="product-summary-breakdown">
                  <span><b>{item.absent}</b> не подключён</span><span><b>{item.disconnected}</b> отключён</span><span><b>{item.unknown}</b> без статуса</span><span><b>{item.not_observed}</b> без записи</span>
                </span>
                <span className="product-summary-card-footer">{item.known_count} из {item.total} с известным состоянием{item.share !== null ? ` · ${Math.round(item.share * 100)}% есть` : ""}<b>Подробнее →</b></span>
              </button>
            ))}
          </div>
          <p className="portfolio-note">Связи по продуктам, карточки компаний и список оснований используют этот же набор фильтров.</p>
        </section>
      )}

      {section === "overview" && activeProductCode && graph && (() => {
        const product = graph.product_summaries.find((item) => item.code === activeProductCode);
        if (!product) return null;
        return <ProductDetailsDialog product={product} catalogItem={facets.products.find((item) => item.code === activeProductCode)} graph={graph} snapshotDate={selectedSnapshot?.snapshot_date} onClose={() => setActiveProductCode(null)} onOpenCompany={openCompany} />;
      })()}

      {section === "graph" && graph && (
        <section className="full-graph-view" aria-labelledby="graph-view-title">
          <div className="section-heading compact-heading"><div><p className="eyebrow">Связи по выбранным продуктам</p><h2 id="graph-view-title">Дерево компаний по продуктам</h2></div><span className="field-hint">Продукты → сегменты → региональные центры → компании · нажмите компанию, чтобы открыть сведения и карточку</span></div>
          <CoverageGraph graph={graph} highlightedClientId={highlightedClientId} selectedGroup="" onSelectGroup={() => undefined} searchQuery={search} onOpenCompany={openCompany} />
        </section>
      )}

      {section === "cards" && selectedSnapshotId && selectedProducts.length > 0 && <EvidenceCardPanel snapshotId={selectedSnapshotId} filters={cardFilters} role={role} focusClientId={focusClientId} />}
      {section === "history" && (
        <section className="workspace-card snapshot-history" aria-labelledby="snapshot-history-title">
          <div className="section-heading"><div><p className="eyebrow">Не сравнение показателей · версии исходных данных</p><h2 id="snapshot-history-title">История срезов</h2></div></div>
          <p className="field-hint">Каждая загрузка и корректировка создаёт отдельную версию. Выбери версию, чтобы открыть портфель по этим данным.</p>
          {snapshots.length ? <div className="snapshot-history-list">{snapshots.map((snapshot) => (
            <button type="button" key={snapshot.snapshot_id} className={`snapshot-history-row${snapshot.snapshot_id === selectedSnapshotId ? " is-current" : ""}`} onClick={() => { setSelectedSnapshotId(snapshot.snapshot_id); onNavigate?.("overview"); }}>
              <span className="snapshot-history-date">{snapshot.snapshot_date}</span><strong>Версия {snapshot.version}</strong><small>{snapshot.snapshot_id === selectedSnapshotId ? "Выбрана" : "Сохранённый срез"}</small><b>{snapshot.snapshot_id === selectedSnapshotId ? "Открыта" : "Открыть портфель →"}</b>
            </button>
          ))}</div> : <p className="empty-state">Срезов пока нет.</p>}
          <SnapshotRevisionPanel onSnapshotCreated={onSnapshotCreated} />
        </section>
      )}
      {section === "import" && role === "administrator" && <><ImportWorkflow onSnapshotCreated={onSnapshotCreated} /><SnapshotDeltaPanel onSnapshotCreated={onSnapshotCreated} /><SnapshotRevisionPanel onSnapshotCreated={onSnapshotCreated} /></>}
      {section === "export" && selectedSnapshotId && graph && selectedProducts.length > 0 && <ExportDialog snapshotId={selectedSnapshotId} snapshotDate={selectedSnapshot?.snapshot_date} filters={cardFilters} filterSummary={activeFilterSummary} filtersHash={graph.filters_hash} groupBy="regional_center" level="clients" includeContext={false} highlightedClientId={highlightedClientId} role={role} />}
    </section>
  );

}
