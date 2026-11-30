import { useEffect, useMemo, useRef, useState } from "react";
import {
  fetchCoverageGraph,
  fetchSnapshotFacets,
  searchCoverageClients,
  type CoverageGraphResponse,
  type SnapshotFacets,
} from "../../api/coverage";
import { listSnapshots, type Snapshot } from "../../api/imports";
import type { DemoRole } from "./DemoRoleSwitcher";
import { CoverageGraph } from "./graph/CoverageGraph";
import { EvidenceCardPanel } from "../evidence-cards/EvidenceCardPanel";
import { BundleAnalysisPanel } from "../bundles/BundleAnalysisPanel";
import { ExportDialog } from "../exports/ExportDialog";
import type { BundleResult } from "../../api/bundles";
import { recordInteraction } from "../journal/interactionEvents";

const EMPTY_FACETS: SnapshotFacets = {
  region: [],
  regional_centers: [],
  segment: [],
  city: [],
  activity_type: [],
  context_products: [],
};

const STATUS_CUES: Record<string, string> = {
  present: "✓",
  absent: "−",
  disconnected: "↘",
  unknown: "?",
};

function percent(value: number | null) {
  return value === null ? null : `${(value * 100).toFixed(1).replace(".", ",")}%`;
}

export function CoverageDashboard({ role = "analysis" }: { role?: DemoRole }) {
  const lastLoggedFilterHash = useRef<string | null>(null);
  const [snapshots, setSnapshots] = useState<Snapshot[]>([]);
  const [selectedSnapshotId, setSelectedSnapshotId] = useState("");
  const [facets, setFacets] = useState<SnapshotFacets>(EMPTY_FACETS);
  const [graph, setGraph] = useState<CoverageGraphResponse | null>(null);
  const [region, setRegion] = useState("");
  const [segment, setSegment] = useState("");
  const [activityType, setActivityType] = useState("");
  const [isActive, setIsActive] = useState("");
  const [dmsState, setDmsState] = useState("");
  const [contextProduct, setContextProduct] = useState("");
  const [matchUnknown, setMatchUnknown] = useState(false);
  const [includeContext, setIncludeContext] = useState(false);
  const [groupBy, setGroupBy] = useState("region");
  const [search, setSearch] = useState("");
  const [highlightedClientId, setHighlightedClientId] = useState<string | null>(null);
  const [searchCount, setSearchCount] = useState<number | null>(null);
  const [loadingSnapshots, setLoadingSnapshots] = useState(true);
  const [loadingGraph, setLoadingGraph] = useState(false);
  const [error, setError] = useState("");
  const [currentBundleRun, setCurrentBundleRun] = useState<BundleResult | null>(null);

  const selectedSnapshot = snapshots.find((snapshot) => snapshot.snapshot_id === selectedSnapshotId) ?? null;
  const aggregates = graph?.aggregates ?? [];
  const totals = useMemo(() => aggregates.reduce(
    (result, item) => ({
      present: result.present + item.present,
      absent: result.absent + item.absent,
      disconnected: result.disconnected + item.disconnected,
      unknown: result.unknown + item.unknown,
      total: result.total + item.total,
      known: result.known + item.known_count,
    }),
    { present: 0, absent: 0, disconnected: 0, unknown: 0, total: 0, known: 0 },
  ), [aggregates]);
  const share = totals.known ? totals.present / totals.known : null;
  const regionOptions = facets.regional_centers.length ? facets.regional_centers : facets.region;
  const cardFilters = useMemo<Record<string, unknown>>(() => ({
    match_unknown_attributes: matchUnknown,
    ...(region ? { regional_centers: [region] } : {}),
    ...(segment ? { segments: [segment] } : {}),
    ...(activityType ? { activity_types: [activityType] } : {}),
    ...(isActive ? { is_active: isActive === "true" } : {}),
    ...(dmsState ? { dms_states: [dmsState] } : {}),
    ...(contextProduct ? { context_products: [{ product_id: contextProduct, state: "present" }] } : {}),
  }), [matchUnknown, region, segment, activityType, isActive, dmsState, contextProduct]);

  useEffect(() => {
    let active = true;
    setLoadingSnapshots(true);
    void listSnapshots(false)
      .then((response) => {
        if (!active) return;
        setSnapshots(response.items);
        const newest = response.items[0];
        if (newest) setSelectedSnapshotId((current) => current || newest.snapshot_id);
      })
      .catch((reason: unknown) => {
        if (active) setError(reason instanceof Error ? reason.message : "Не удалось загрузить версии срезов");
      })
      .finally(() => { if (active) setLoadingSnapshots(false); });
    return () => { active = false; };
  }, []);

  useEffect(() => {
    if (!selectedSnapshotId) return;
    let active = true;
    void fetchSnapshotFacets(selectedSnapshotId)
      .then((snapshot) => { if (active) setFacets(snapshot.facets); })
      .catch((reason: unknown) => {
        if (active) setError(reason instanceof Error ? reason.message : "Не удалось получить фильтры среза");
      });
    return () => { active = false; };
  }, [selectedSnapshotId]);

  useEffect(() => {
    if (!selectedSnapshotId) return;
    let active = true;
    const params = new URLSearchParams({
      snapshot_id: selectedSnapshotId,
      group_by: groupBy,
      level: "clients",
      match_unknown_attributes: String(matchUnknown),
      include_context: String(includeContext),
    });
    if (region) params.append("region", region);
    if (segment) params.append("segment", segment);
    if (activityType) params.append("activity_type", activityType);
    if (isActive) params.append("is_active", isActive);
    if (dmsState) params.append("dms_state", dmsState);
    if (contextProduct) params.append("context_product", `${contextProduct}:present`);
    setLoadingGraph(true);
    setError("");
    void fetchCoverageGraph(params)
      .then((response) => { if (active) setGraph(response); })
      .catch((reason: unknown) => {
        if (active) setError(reason instanceof Error ? reason.message : "Не удалось загрузить покрытие");
      })
      .finally(() => { if (active) setLoadingGraph(false); });
    return () => { active = false; };
  }, [selectedSnapshotId, groupBy, region, segment, activityType, isActive, dmsState, contextProduct, matchUnknown, includeContext]);

  useEffect(() => {
    const filtersHash = graph?.filters_hash;
    if (!filtersHash) return;
    if (lastLoggedFilterHash.current === null) {
      lastLoggedFilterHash.current = filtersHash;
      return;
    }
    if (lastLoggedFilterHash.current === filtersHash) return;
    lastLoggedFilterHash.current = filtersHash;
    recordInteraction("ui.filters_changed", { demoRole: role, snapshotId: selectedSnapshotId, filtersHash });
  }, [graph?.filters_hash, role, selectedSnapshotId]);

  useEffect(() => {
    if (!selectedSnapshotId || search.trim().length < 2) {
      setHighlightedClientId(null);
      setSearchCount(null);
      return;
    }
    let active = true;
    const filters = new URLSearchParams({ match_unknown_attributes: String(matchUnknown) });
    if (region) filters.append("region", region);
    if (segment) filters.append("segment", segment);
    if (activityType) filters.append("activity_type", activityType);
    if (isActive) filters.append("is_active", isActive);
    if (dmsState) filters.append("dms_state", dmsState);
    if (contextProduct) filters.append("context_product", `${contextProduct}:present`);
    const timeout = window.setTimeout(() => {
      void searchCoverageClients(selectedSnapshotId, search.trim(), filters)
        .then((response) => {
          if (!active) return;
          setSearchCount(response.total);
          setHighlightedClientId(response.items[0]?.source_client_id ?? null);
        })
        .catch((reason: unknown) => {
          if (active) setError(reason instanceof Error ? reason.message : "Поиск не выполнен");
        });
    }, 180);
    return () => { active = false; window.clearTimeout(timeout); };
  }, [selectedSnapshotId, search, region, segment, activityType, isActive, dmsState, contextProduct, matchUnknown]);

  function clearFilters() {
    setRegion("");
    setSegment("");
    setActivityType("");
    setIsActive("");
    setDmsState("");
    setContextProduct("");
    setMatchUnknown(false);
  }

  return (
    <section className="coverage-dashboard" aria-labelledby="coverage-title">
      <div className="section-heading coverage-heading">
        <div>
          <p className="eyebrow">{role === "administrator" ? "Администратор" : "Пользователь анализа"} · демонстрационная роль</p>
          <h2 id="coverage-title">Покрытие портфеля</h2>
        </div>
        <span className="data-badge">СИНТЕТИЧЕСКИЕ ДАННЫЕ</span>
      </div>

      <div className="coverage-toolbar">
        <label className="field" htmlFor="coverage-snapshot">
          <span>Дата и версия среза</span>
          <select
            id="coverage-snapshot"
            value={selectedSnapshotId}
            onChange={(event) => {
              const nextSnapshotId = event.currentTarget.value;
              const nextSnapshot = snapshots.find((snapshot) => snapshot.snapshot_id === nextSnapshotId);
              if (nextSnapshot && nextSnapshotId !== selectedSnapshotId) {
                recordInteraction("ui.snapshot_selected", {
                  demoRole: role,
                  snapshotId: nextSnapshot.snapshot_id,
                  snapshotVersion: nextSnapshot.version,
                });
                lastLoggedFilterHash.current = null;
              }
              setSelectedSnapshotId(nextSnapshotId);
              setRegion(""); setSegment(""); setActivityType(""); setDmsState(""); setContextProduct("");
            }}
            disabled={loadingSnapshots || snapshots.length === 0}
          >
            {snapshots.map((snapshot) => (
              <option key={snapshot.snapshot_id} value={snapshot.snapshot_id}>
                {snapshot.snapshot_date} · версия {snapshot.version}
              </option>
            ))}
          </select>
        </label>
        {selectedSnapshot && <span className="snapshot-selection">Выбран срез {selectedSnapshot.snapshot_date}, версия {selectedSnapshot.version}</span>}
      </div>

      {snapshots.length === 0 && !loadingSnapshots ? (
        <p className="empty-state">Нет сохранённых срезов. Сначала подготовьте synthetic-портфель.</p>
      ) : (
        <>
          <fieldset className="coverage-filters">
            <legend>Фильтры выборки</legend>
            <div className="filter-grid">
              <label className="field"><span>Регион</span><select value={region} onChange={(event) => setRegion(event.currentTarget.value)}><option value="">Все регионы</option>{regionOptions.map((value) => <option key={value}>{value}</option>)}</select></label>
              <label className="field"><span>Сегмент</span><select value={segment} onChange={(event) => setSegment(event.currentTarget.value)}><option value="">Все сегменты</option>{facets.segment.map((value) => <option key={value}>{value}</option>)}</select></label>
              <label className="field"><span>Вид деятельности</span><select value={activityType} onChange={(event) => setActivityType(event.currentTarget.value)}><option value="">Все виды деятельности</option>{facets.activity_type.map((value) => <option key={value}>{value}</option>)}</select></label>
              <label className="field"><span>Активность клиента</span><select value={isActive} onChange={(event) => setIsActive(event.currentTarget.value)}><option value="">Без фильтра</option><option value="true">Активный</option><option value="false">Не активный</option></select></label>
              <label className="field"><span>Состояние ДМС</span><select value={dmsState} onChange={(event) => setDmsState(event.currentTarget.value)}><option value="">Все состояния</option><option value="present">Есть</option><option value="absent">Не обнаружен</option><option value="disconnected">Отключён</option><option value="unknown">Неизвестно</option></select></label>
              <label className="field"><span>Банковский продукт-контекст</span><select value={contextProduct} onChange={(event) => setContextProduct(event.currentTarget.value)}><option value="">Все клиенты</option>{facets.context_products.map((item) => <option value={item.product_id} key={item.product_id}>{item.label}</option>)}</select></label>
              <label className="field"><span>Группировать по</span><select value={groupBy} onChange={(event) => setGroupBy(event.currentTarget.value)}><option value="region">Региону</option><option value="segment">Сегменту</option><option value="city">Городу</option><option value="activity_type">Виду деятельности</option></select></label>
              <label className="field"><span>Найти клиента</span><input type="search" value={search} onChange={(event) => setSearch(event.currentTarget.value)} placeholder="Название, DEMO-ID или синтетический ИНН" aria-label="Поиск по названию, Client ID или ИНН" /></label>
            </div>
            <div className="filter-options">
              <label className="checkbox-row"><input type="checkbox" checked={matchUnknown} onChange={(event) => setMatchUnknown(event.currentTarget.checked)} /><span>Включать клиентов с неизвестными значениями отфильтрованных атрибутов</span></label>
              <label className="checkbox-row"><input type="checkbox" checked={includeContext} onChange={(event) => setIncludeContext(event.currentTarget.checked)} /><span>Показывать банковские продукты только как контекст</span></label>
              <button type="button" className="button button-quiet" onClick={clearFilters}>Сбросить фильтры</button>
            </div>
          </fieldset>

          {searchCount !== null && <p className="field-hint search-result">Найдено клиентов: {searchCount}{highlightedClientId ? ` · выделен ${highlightedClientId}` : ""}</p>}
          {error && <p className="notice notice-error" role="alert">{error}</p>}
          {graph && (
            <>
              <section className="coverage-summary" aria-labelledby="coverage-summary-title">
                <div className="summary-heading">
                  <div><h3 id="coverage-summary-title">Сводка ДМС</h3><p>Доля рассчитывается по клиентам с известным состоянием; отключённые остаются отдельной категорией.</p></div>
                  {loadingGraph && <span role="status">Обновляю…</span>}
                </div>
                <p className="summary-statement">
                  {totals.known} из {totals.total} клиентов имеют известное состояние ДМС.
                  {share === null ? " Доля подключения не показывается: нет известных состояний." : ` Доля подключённых среди известных: ${percent(share)}.`}
                </p>
                <div className="summary-metrics">
                  <div><span>Есть</span><strong>{totals.present}</strong></div>
                  <div><span>Не обнаружен</span><strong>{totals.absent}</strong></div>
                  <div><span>Отключён</span><strong>{totals.disconnected}</strong></div>
                  <div><span>Неизвестно</span><strong>{totals.unknown}</strong></div>
                  <div><span>Размер группы</span><strong>{totals.total}</strong></div>
                  <div><span>Известный знаменатель</span><strong>{totals.known}</strong></div>
                </div>
                <h4>Распределение по группам</h4>
                <div className="table-scroll">
                  <table>
                    <thead><tr><th scope="col">Группа</th><th scope="col">Есть</th><th scope="col">Не обнаружен</th><th scope="col">Отключён</th><th scope="col">Неизвестно</th><th scope="col">Размер</th><th scope="col">Знаменатель</th><th scope="col">Доля среди известных</th></tr></thead>
                    <tbody>{aggregates.map((item) => <tr key={item.group}><th scope="row">{item.group}</th><td>{item.present}</td><td>{item.absent}</td><td>{item.disconnected}</td><td>{item.unknown}</td><td>{item.total}</td><td>{item.known_count}</td><td>{percent(item.observed_share) ?? "—"}</td></tr>)}</tbody>
                  </table>
                </div>
              </section>

              <section className="coverage-legend" aria-labelledby="legend-title">
                <h3 id="legend-title">Легенда состояний</h3>
                <ul>{graph.legend.map((item) => <li key={item.state}><span className={`legend-mark state-${item.state}`} aria-hidden="true">{STATUS_CUES[item.state]}</span><span>{item.label}</span></li>)}</ul>
              </section>
              <CoverageGraph graph={graph} highlightedClientId={highlightedClientId} />
              <p className="field-hint filter-hash">Фильтры: {graph.filters_hash}{Object.keys(graph.excluded_by_unknown).length > 0 ? ` · исключено из-за неизвестных значений: ${Object.values(graph.excluded_by_unknown).reduce((sum, count) => sum + count, 0)}` : ""}</p>
            </>
          )}
          {!graph && loadingGraph && <p role="status" className="empty-state">Загружаю покрытие…</p>}
        </>
      )}
      {selectedSnapshotId && <EvidenceCardPanel snapshotId={selectedSnapshotId} filters={cardFilters} role={role} />}
      {selectedSnapshotId && <BundleAnalysisPanel snapshotId={selectedSnapshotId} filters={cardFilters} role={role} onRunCreated={setCurrentBundleRun} />}
      {selectedSnapshotId && graph && <ExportDialog snapshotId={selectedSnapshotId} filters={cardFilters} filtersHash={graph.filters_hash} groupBy={groupBy} level="clients" includeContext={includeContext} highlightedClientId={highlightedClientId} role={role} currentBundleRun={currentBundleRun} />}
    </section>
  );
}
