import { useCallback, useEffect, useMemo, useRef, useState, type MouseEvent as ReactMouseEvent, type PointerEvent as ReactPointerEvent } from "react";
import type { CoverageGraphResponse, CoverageNode, ProductState, ProductStateSummary } from "../../../api/coverage";

const STATE: Record<ProductState, { title: string; short: string; className: string }> = {
  present: { title: "Есть по данным среза", short: "Есть", className: "present" },
  absent: { title: "В срезе указано, что продукт не подключён", short: "Не подключён", className: "absent" },
  disconnected: { title: "Отключён", short: "Отключён", className: "disconnected" },
  unknown: { title: "Запись о продукте есть, но статус не указан", short: "Статус не указан", className: "unknown" },
  not_observed: { title: "Записи о продукте в срезе нет", short: "Нет записи", className: "not-observed" },
};

const X = { product: 92, segment: 350, region: 620, company: 890 };
const R = { product: 52, segment: 34, region: 29, company: 20 };
const LEAF_ROW = 46;
const REGION_GAP = 46;
const SEGMENT_GAP = 30;
const PRODUCT_GAP = 90;
const TREE_TOP = 104;
const TREE_WIDTH = 1190;
const MIN_ZOOM = 0.4;
const MAX_ZOOM = 2;

function clampZoom(value: number): number {
  return Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, Math.round(value * 100) / 100));
}

type TreeNode =
  | {
    key: string;
    kind: "product";
    x: number;
    y: number;
    label: string;
    sublabel: string;
    count: number;
    color: "bank" | "nbs";
  }
  | {
    key: string;
    kind: "segment";
    x: number;
    y: number;
    label: string;
    count: number;
  }
  | {
    key: string;
    kind: "region";
    x: number;
    y: number;
    label: string;
    count: number;
  }
  | {
    key: string;
    kind: "company";
    x: number;
    y: number;
    company: CoverageNode;
  };

type TreeEdge = {
  key: string;
  from: { x: number; y: number };
  to: { x: number; y: number };
  productCode: string;
  segment?: string;
  region?: string;
  companyId?: string;
};

type TreeLayout = { nodes: TreeNode[]; edges: TreeEdge[]; width: number; height: number };

function buildTreeLayout(graph: CoverageGraphResponse): TreeLayout {
  const productNodes = graph.nodes.filter((node) => node.type === "product");
  const clientNodes = graph.nodes.filter((node) => node.type === "client");
  const nodes: TreeNode[] = [];
  const edges: TreeEdge[] = [];
  let cursor = TREE_TOP;

  for (const product of productNodes) {
    const code = product.code ?? "";
    const connected = clientNodes.filter((client) => (
      client.product_states?.some((state) => state.code === code && state.state === "present")
    ));
    const productColor: "bank" | "nbs" = product.kind === "bank" ? "bank" : "nbs";
    if (connected.length === 0) {
      const y = cursor + R.product;
      nodes.push({
        key: `product:${code}`, kind: "product", x: X.product, y, label: product.label, sublabel: `0 из ${product.total ?? clientNodes.length} компаний`,
        count: 0, color: productColor,
      });
      cursor = y + R.product + PRODUCT_GAP;
      continue;
    }

    const segmentMap = new Map<string, Map<string, CoverageNode[]>>();
    for (const client of connected) {
      const segment = client.segment || "Не указан";
      const region = client.region || "Не указан";
      if (!segmentMap.has(segment)) segmentMap.set(segment, new Map());
      const regionMap = segmentMap.get(segment)!;
      if (!regionMap.has(region)) regionMap.set(region, []);
      regionMap.get(region)!.push(client);
    }
    const segmentNames = [...segmentMap.keys()].sort((left, right) => left.localeCompare(right, "ru-RU"));
    const segmentYs: number[] = [];

    for (const segmentName of segmentNames) {
      const regionMap = segmentMap.get(segmentName)!;
      const regionNames = [...regionMap.keys()].sort((left, right) => left.localeCompare(right, "ru-RU"));
      const regionEntries: Array<{ name: string; y: number }> = [];
      for (const regionName of regionNames) {
        const companies = regionMap.get(regionName)!.slice().sort((left, right) => left.label.localeCompare(right.label, "ru-RU"));
        const leafEntries = companies.map((company) => {
          const y = cursor + LEAF_ROW / 2;
          cursor += LEAF_ROW;
          return { company, y };
        });
        cursor += REGION_GAP;
        const regionY = (leafEntries[0].y + leafEntries[leafEntries.length - 1].y) / 2;
        nodes.push({ key: `region:${code}:${segmentName}:${regionName}`, kind: "region", x: X.region, y: regionY, label: regionName, count: leafEntries.length });
        for (const leaf of leafEntries) {
          nodes.push({ key: `company:${code}:${leaf.company.id}`, kind: "company", x: X.company, y: leaf.y, company: leaf.company });
          edges.push({
            key: `edge:region:${code}:${segmentName}:${regionName}->${leaf.company.id}`,
            from: { x: X.region + R.region, y: regionY },
            to: { x: X.company - R.company, y: leaf.y },
            productCode: code, segment: segmentName, region: regionName, companyId: leaf.company.id,
          });
        }
        regionEntries.push({ name: regionName, y: regionY });
      }
      const segmentY = (regionEntries[0].y + regionEntries[regionEntries.length - 1].y) / 2;
      const segmentKey = `segment:${code}:${segmentName}`;
      nodes.push({
        key: segmentKey, kind: "segment", x: X.segment, y: segmentY, label: segmentName,
        count: connected.filter((client) => (client.segment || "Не указан") === segmentName).length,
      });
      for (const region of regionEntries) {
        edges.push({
          key: `edge:${segmentKey}->region:${code}:${segmentName}:${region.name}`,
          from: { x: X.segment + R.segment, y: segmentY },
          to: { x: X.region - R.region, y: region.y },
          productCode: code, segment: segmentName, region: region.name,
        });
      }
      segmentYs.push(segmentY);
      cursor += SEGMENT_GAP;
    }

    const productY = (segmentYs[0] + segmentYs[segmentYs.length - 1]) / 2;
    const productKey = `product:${code}`;
    nodes.push({
      key: productKey, kind: "product", x: X.product, y: productY, label: product.label,
      sublabel: `${connected.length} из ${product.total ?? clientNodes.length} компаний`,
      count: connected.length, color: productColor,
    });
    for (const segmentName of segmentNames) {
      const segment = nodes.find((node) => node.key === `segment:${code}:${segmentName}`);
      if (!segment) continue;
      edges.push({
        key: `edge:${productKey}->segment:${code}:${segmentName}`,
        from: { x: X.product + R.product, y: productY },
        to: { x: X.segment - R.segment, y: segment.y },
        productCode: code, segment: segmentName,
      });
    }
    cursor += PRODUCT_GAP;
  }
  return { nodes, edges, width: TREE_WIDTH, height: Math.max(cursor + 20, 380) };
}

function StateChip({ state }: { state: ProductStateSummary }) {
  const marker = STATE[state.state] ?? STATE.not_observed;
  return (
    <span className={`g6-state-chip state-${marker.className}`} title={`${state.name}: ${marker.title}`}>
      <i /><b>{state.name}</b><em>{marker.short}</em>
    </span>
  );
}

export function CoverageGraph({
  graph,
  highlightedClientId,
  compact = false,
  searchQuery = "",
  onOpenCompany,
}: {
  graph: CoverageGraphResponse;
  highlightedClientId: string | null;
  selectedGroup?: string;
  onSelectGroup?: (label: string) => void;
  compact?: boolean;
  searchQuery?: string;
  onOpenCompany?: (sourceClientId: string) => void;
}) {
  const viewportRef = useRef<HTMLDivElement | null>(null);
  const [selectedClientId, setSelectedClientId] = useState<string | null>(null);
  const [zoom, setZoom] = useState(1);
  const zoomRef = useRef(1);
  const [panning, setPanning] = useState(false);
  const dragState = useRef<{ pointerId: number; x: number; y: number; scrollLeft: number; scrollTop: number; moved: boolean } | null>(null);
  const draggedRef = useRef(false);
  const layout = useMemo(() => buildTreeLayout(graph), [graph]);
  const clients = graph.nodes.filter((node) => node.type === "client");
  const products = graph.nodes.filter((node) => node.type === "product");
  const selectedClient = clients.find((client) => client.id === selectedClientId) ?? null;
  useEffect(() => {
    if (!selectedClient) return;
    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") setSelectedClientId(null);
    }
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [selectedClient]);
  const productColors = useMemo(() => {
    const colors = new Map<string, "bank" | "nbs">();
    products.forEach((product) => colors.set(product.code ?? "", product.kind === "bank" ? "bank" : "nbs"));
    return colors;
  }, [products]);

  const highlightedEdgeKeys = useMemo(() => {
    const keys = new Set<string>();
    if (!selectedClient) return keys;
    const presentCodes = new Set(
      (selectedClient.product_states ?? []).filter((state) => state.state === "present").map((state) => state.code),
    );
    const segment = selectedClient.segment || "Не указан";
    const region = selectedClient.region || "Не указан";
    for (const edge of layout.edges) {
      if (!presentCodes.has(edge.productCode)) continue;
      if (edge.companyId === selectedClient.id) keys.add(edge.key);
      else if (edge.companyId === undefined && edge.region === region && edge.segment === segment) keys.add(edge.key);
      else if (edge.companyId === undefined && edge.region === undefined && edge.segment === segment) keys.add(edge.key);
    }
    return keys;
  }, [layout.edges, selectedClient]);

  const applyZoom = useCallback((nextZoom: number, anchor?: { clientX: number; clientY: number }) => {
    const viewport = viewportRef.current;
    const previous = zoomRef.current;
    const target = clampZoom(nextZoom);
    if (target === previous) return;
    zoomRef.current = target;
    setZoom(target);
    if (!viewport) return;
    const rect = viewport.getBoundingClientRect();
    const offsetX = anchor ? anchor.clientX - rect.left : viewport.clientWidth / 2;
    const offsetY = anchor ? anchor.clientY - rect.top : viewport.clientHeight / 2;
    const contentX = viewport.scrollLeft + offsetX;
    const contentY = viewport.scrollTop + offsetY;
    const ratio = target / previous;
    const adjust = () => {
      viewport.scrollLeft = contentX * ratio - offsetX;
      viewport.scrollTop = contentY * ratio - offsetY;
    };
    if (typeof requestAnimationFrame === "function") requestAnimationFrame(adjust);
    else adjust();
  }, []);

  const fitWidth = useCallback(() => {
    const viewport = viewportRef.current;
    if (!viewport || viewport.clientWidth <= 0) return;
    applyZoom((viewport.clientWidth - 2) / layout.width);
    if (typeof requestAnimationFrame === "function") requestAnimationFrame(() => { viewport.scrollLeft = 0; });
    else viewport.scrollLeft = 0;
  }, [applyZoom, layout.width]);

  useEffect(() => {
    const viewport = viewportRef.current;
    if (!viewport) return;
    function handleWheel(event: WheelEvent) {
      if (!(event.ctrlKey || event.metaKey)) return;
      event.preventDefault();
      applyZoom(zoomRef.current * (event.deltaY < 0 ? 1.1 : 1 / 1.1), { clientX: event.clientX, clientY: event.clientY });
    }
    viewport.addEventListener("wheel", handleWheel, { passive: false });
    return () => viewport.removeEventListener("wheel", handleWheel);
  }, [applyZoom, layout.width, layout.height]);

  function handlePointerDown(event: ReactPointerEvent<HTMLDivElement>) {
    if (event.pointerType === "mouse" && event.button !== 0) return;
    const viewport = viewportRef.current;
    if (!viewport) return;
    draggedRef.current = false;
    dragState.current = {
      pointerId: event.pointerId, x: event.clientX, y: event.clientY,
      scrollLeft: viewport.scrollLeft, scrollTop: viewport.scrollTop, moved: false,
    };
  }

  function handlePointerMove(event: ReactPointerEvent<HTMLDivElement>) {
    const drag = dragState.current;
    const viewport = viewportRef.current;
    if (!drag || !viewport || drag.pointerId !== event.pointerId) return;
    const dx = event.clientX - drag.x;
    const dy = event.clientY - drag.y;
    if (!drag.moved && Math.hypot(dx, dy) > 4) {
      drag.moved = true;
      draggedRef.current = true;
      setPanning(true);
      viewport.setPointerCapture?.(event.pointerId);
    }
    if (!drag.moved) return;
    viewport.scrollLeft = drag.scrollLeft - dx;
    viewport.scrollTop = drag.scrollTop - dy;
  }

  function handlePointerUp(event: ReactPointerEvent<HTMLDivElement>) {
    const drag = dragState.current;
    if (!drag || drag.pointerId !== event.pointerId) return;
    dragState.current = null;
    setPanning(false);
    const viewport = viewportRef.current;
    if (viewport?.hasPointerCapture?.(event.pointerId)) viewport.releasePointerCapture(event.pointerId);
  }

  function handleClickCapture(event: ReactMouseEvent<HTMLDivElement>) {
    if (!draggedRef.current) return;
    draggedRef.current = false;
    event.preventDefault();
    event.stopPropagation();
  }

  const hasCompanies = layout.nodes.some((node) => node.kind === "company");
  const exactQuery = searchQuery.trim();

  return (
    <section className={`coverage-graph-panel${compact ? " is-compact" : ""}`} aria-label="Интерактивное дерево связей продуктов и компаний">
      <div className="graph-toolbar">
        <div className="graph-toolbar-main">
          <div className="graph-guide">
            Дерево связей: <strong>продукты</strong> → <strong>сегменты</strong> → <strong>региональные центры</strong> → <strong>компании</strong>
          </div>
          <div className="graph-legend">
            <span><i className="legend-bank" /> Банковский продукт</span>
            <span><i className="legend-nbs" /> Небанковский продукт</span>
            <span><i className="legend-present" /> Подключённый продукт</span>
          </div>
        </div>
        <div className="graph-viewport-controls" aria-label="Управление масштабом графа">
          <div className="graph-zoom-controls" role="group" aria-label="Масштаб графа">
            <button type="button" onClick={() => applyZoom(zoom - 0.1)} aria-label="Уменьшить масштаб" title="Уменьшить масштаб">−</button>
            <span className="graph-zoom-value" aria-live="polite">{Math.round(zoom * 100)}%</span>
            <button type="button" onClick={() => applyZoom(zoom + 0.1)} aria-label="Увеличить масштаб" title="Увеличить масштаб">+</button>
            <button type="button" onClick={() => applyZoom(1)}>100%</button>
            <button type="button" onClick={fitWidth}>По ширине</button>
          </div>
          <button type="button" onClick={() => { viewportRef.current?.scrollTo({ top: 0, left: 0, behavior: "smooth" }); }}>К началу</button>
          <small>Колесо — прокрутка · Ctrl/⌘ + колесо — масштаб · перетаскивание — сдвиг</small>
        </div>
      </div>

      {graph.aggregated && <p className="notice notice-warning">В выборке много компаний, поэтому показаны только продукты и сводные числа. Уточните фильтры, чтобы открыть дерево компаний.</p>}
      {products.length === 0 && clients.length === 0 ? (
        <p className="empty-state">По текущим фильтрам продукты и компании не найдены.</p>
      ) : (
        <div
          ref={viewportRef}
          className={`coverage-g6-viewport graph-tree-viewport${panning ? " is-panning" : ""}`}
          style={{ height: compact ? 350 : 680 }}
          aria-label="Прокручиваемая область дерева"
          onPointerDown={handlePointerDown}
          onPointerMove={handlePointerMove}
          onPointerUp={handlePointerUp}
          onPointerCancel={handlePointerUp}
          onClickCapture={handleClickCapture}
        >
          {!hasCompanies && (
            <p className="graph-search-empty graph-tree-empty">
              {exactQuery
                ? `По запросу «${exactQuery}» нет компаний с подключённым выбранным продуктом.`
                : "По текущим фильтрам нет компаний с подключённым выбранным продуктом. Проверьте продукты или сбросьте фильтры."}
            </p>
          )}
          <div className="coverage-g6-zoom-shell" style={{ width: layout.width * zoom, height: layout.height * zoom }}>
            <div
              className="coverage-g6-canvas graph-tree-canvas"
              style={{ width: layout.width, height: layout.height, transform: `scale(${zoom})`, transformOrigin: "top left" }}
              aria-label="Дерево выбранных продуктов, сегментов, региональных центров и компаний"
            >
              <div className="g6-tree-column-title" style={{ left: X.product }}>ПРОДУКТЫ</div>
              <div className="g6-tree-column-title" style={{ left: X.segment }}>СЕГМЕНТЫ</div>
              <div className="g6-tree-column-title" style={{ left: X.region }}>РЕГИОНАЛЬНЫЕ ЦЕНТРЫ</div>
              <div className="g6-tree-column-title" style={{ left: X.company }}>КОМПАНИИ</div>

              <svg className="coverage-graph-links" width={layout.width} height={layout.height} aria-hidden="true">
                {layout.edges.map((edge) => {
                  const highlighted = highlightedEdgeKeys.has(edge.key);
                  const color = highlighted ? "#1f8760" : productColors.get(edge.productCode) === "bank" ? "#7ea8cf" : "#a291cb";
                  const gap = Math.max(36, (edge.to.x - edge.from.x) * 0.45);
                  return (
                    <path
                      key={edge.key}
                      d={`M ${edge.from.x} ${edge.from.y} C ${edge.from.x + gap} ${edge.from.y}, ${edge.to.x - gap} ${edge.to.y}, ${edge.to.x} ${edge.to.y}`}
                      stroke={color}
                      strokeWidth={highlighted ? 2.2 : 1.4}
                      opacity={highlighted ? 0.95 : selectedClient ? 0.32 : 0.58}
                      fill="none"
                    />
                  );
                })}
              </svg>

              {layout.nodes.map((node) => {
                if (node.kind === "company") {
                  const company = node.company;
                  const highlighted = highlightedClientId === company.source_client_id || selectedClientId === company.id;
                  const initials = (company.label || "К").replace(/[«"']/g, "").trim().slice(0, 1).toLocaleUpperCase("ru-RU");
                  return (
                    <button
                      key={node.key}
                      type="button"
                      className={`g6-tree-leaf${highlighted ? " is-highlighted" : ""}${selectedClientId === company.id ? " is-selected" : ""}`}
                      style={{ left: node.x - R.company, top: node.y - R.company, height: R.company * 2 }}
                      onClick={() => setSelectedClientId(company.id)}
                      aria-haspopup="dialog"
                      aria-pressed={selectedClientId === company.id}
                      aria-label={`${company.label}: открыть сведения`}
                    >
                      <span className="g6-tree-circle g6-tree-company-circle" style={{ width: R.company * 2, height: R.company * 2 }}>{initials}</span>
                      <span className="g6-tree-leaf-label">
                        <strong title={company.label}>{company.label}</strong>
                        <small>{company.source_client_id}</small>
                      </span>
                    </button>
                  );
                }
                if (node.kind === "product") {
                  return (
                    <div key={node.key} className={`g6-tree-static-node is-product is-${node.color}`} style={{ left: node.x, top: node.y }}>
                      <span className="g6-tree-circle g6-tree-product-circle" style={{ width: R.product * 2, height: R.product * 2 }}>
                        <b>{node.count}</b>
                        <small>компаний</small>
                      </span>
                      <span className="g6-tree-label is-below is-product-label">
                        <strong title={node.label}>{node.label}</strong>
                        <small>{node.sublabel}</small>
                      </span>
                    </div>
                  );
                }
                if (node.kind === "segment") {
                  return (
                    <div key={node.key} className="g6-tree-static-node is-segment" style={{ left: node.x, top: node.y }}>
                      <span className="g6-tree-circle g6-tree-segment-circle" style={{ width: R.segment * 2, height: R.segment * 2 }}>
                        <b>{node.label}</b>
                        <small>{node.count} комп.</small>
                      </span>
                    </div>
                  );
                }
                return (
                  <div key={node.key} className="g6-tree-static-node is-region" style={{ left: node.x, top: node.y }}>
                    <span className="g6-tree-circle g6-tree-region-circle" style={{ width: R.region * 2, height: R.region * 2 }}>
                      <b>{node.count}</b>
                      <small>комп.</small>
                    </span>
                    <span className="g6-tree-label is-below is-region-label">
                      <strong title={node.label}>{node.label}</strong>
                    </span>
                  </div>
                );
              })}
            </div>
          </div>
        </div>
      )}
      <p className="graph-footnote">
        В дереве показаны компании с подключённым выбранным продуктом; компания с несколькими выбранными продуктами встречается в нескольких ветках.
        Состояния «не подключён», «отключён», «нет записи» и «статус не указан» смотрите в портфеле и карточках компаний.
        Нажмите на компанию, чтобы открыть её сведения в отдельном окне.
      </p>

      {selectedClient && (
        <div
          className="graph-tree-modal-backdrop"
          onMouseDown={(event) => { if (event.target === event.currentTarget) setSelectedClientId(null); }}
        >
          <section
            className="graph-tree-modal"
            role="dialog"
            aria-modal="true"
            aria-labelledby="graph-tree-modal-title"
          >
            <header>
              <div>
                <p className="eyebrow">
                  {selectedClient.source_client_id}{selectedClient.inn ? ` · ИНН ${selectedClient.inn}` : ""}
                </p>
                <h3 id="graph-tree-modal-title">{selectedClient.label}</h3>
              </div>
              <button
                type="button"
                className="graph-tree-modal-close"
                onClick={() => setSelectedClientId(null)}
                aria-label="Закрыть сведения о компании"
              >
                ×
              </button>
            </header>
            <dl className="graph-tree-modal-facts">
              <div><dt>Региональный центр</dt><dd>{selectedClient.region || "Не указан"}</dd></div>
              <div><dt>Сегмент</dt><dd>{selectedClient.segment || "Не указан"}</dd></div>
              <div><dt>Город</dt><dd>{selectedClient.city || "Не указан"}</dd></div>
              <div><dt>Вид деятельности</dt><dd>{selectedClient.activity_type || "Не указан"}</dd></div>
              <div><dt>Численность</dt><dd>{selectedClient.employee_count != null ? `${selectedClient.employee_count} сотрудников` : "Не указана"}</dd></div>
              <div>
                <dt>Активность</dt>
                <dd>{selectedClient.is_active == null ? "Не указана" : selectedClient.is_active ? "Активный клиент" : "Не активный клиент"}</dd>
              </div>
            </dl>
            <div className="graph-tree-modal-products">
              <h4>Продукты в выбранном срезе</h4>
              {selectedClient.product_states && selectedClient.product_states.length > 0 ? (
                <div className="g6-company-states">
                  {selectedClient.product_states.map((state) => <StateChip key={state.code} state={state} />)}
                </div>
              ) : (
                <p className="field-hint">Состояния продуктов для этой компании не записаны.</p>
              )}
            </div>
            <footer>
              <button type="button" className="button button-secondary" onClick={() => setSelectedClientId(null)}>
                Закрыть
              </button>
              {onOpenCompany && selectedClient.source_client_id && (
                <button
                  type="button"
                  className="button button-primary g6-open-card"
                  onClick={() => onOpenCompany(selectedClient.source_client_id!)}
                >
                  Открыть карточку компании →
                </button>
              )}
            </footer>
          </section>
        </div>
      )}
    </section>
  );
}
