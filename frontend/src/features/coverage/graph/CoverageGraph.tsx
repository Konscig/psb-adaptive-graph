import { useCallback, useEffect, useMemo, useRef, useState, type MouseEvent as ReactMouseEvent, type PointerEvent as ReactPointerEvent } from "react";
import type { CoverageGraphResponse, CoverageNode, ProductState, ProductStateSummary } from "../../../api/coverage";

const STATE: Record<ProductState, { title: string; short: string; className: string }> = {
  present: { title: "Есть по данным среза", short: "Есть", className: "present" },
  absent: { title: "В срезе указано, что продукт не подключён", short: "Не подключён", className: "absent" },
  disconnected: { title: "Отключён", short: "Отключён", className: "disconnected" },
  unknown: { title: "Запись о продукте есть, но статус не указан", short: "Статус не указан", className: "unknown" },
  not_observed: { title: "Записи о продукте в срезе нет", short: "Нет записи", className: "not-observed" },
};

type FilterNode = { id: string; label: string; value: string; match: (client: CoverageNode) => boolean };

function filterNodes(graph: CoverageGraphResponse, searchQuery?: string): FilterNode[] {
  const filters = graph.applied_filters ?? {};
  const clients = graph.nodes.filter((node) => node.type === "client");
  const nodes: FilterNode[] = [];
  const regions = Array.from(new Set(clients.map((client) => client.region || "Не указано"))).sort((left, right) => left.localeCompare(right, "ru-RU"));
  for (const value of regions) {
    nodes.push({
      id: `filter:region:${value}`,
      label: "Региональный центр",
      value,
      match: (client) => (client.region || "Не указано") === value,
    });
  }
  if (regions.length === 0) {
    const selectedRegions = filters.regional_centers;
    if (Array.isArray(selectedRegions)) {
      selectedRegions.forEach((item) => nodes.push({
        id: `filter:regional_centers:${item}`, label: "Региональный центр", value: String(item),
        match: () => true,
      }));
    }
  }
  const addValues = (key: string, title: string) => {
    const value = filters[key];
    if (Array.isArray(value)) {
      value.forEach((item) => nodes.push({
        id: `filter:${key}:${item}`, label: title, value: String(item), match: () => true,
      }));
    }
  };
  addValues("segments", "Сегмент");
  addValues("activity_types", "Вид деятельности");
  if (typeof filters.is_active === "boolean") {
    nodes.push({
      id: "filter:is_active", label: "Активность клиента",
      value: filters.is_active ? "Активный клиент" : "Не активный клиент", match: () => true,
    });
  }
  if (searchQuery?.trim()) {
    nodes.push({
      id: "filter:search", label: "Поиск по компаниям", value: `«${searchQuery.trim()}»`, match: () => true,
    });
  }
  return nodes;
}

function ProductCard({ item }: { item: CoverageNode }) {
  const total = item.total ?? 0;
  const present = item.present ?? 0;
  const known = item.known_count ?? 0;
  const bar = total ? Math.max(0, Math.min(100, (present / total) * 100)) : 0;
  return (
    <article className={`g6-product-card ${item.kind === "bank" ? "is-bank" : "is-nbs"}`}>
      <span className="g6-product-kicker">{item.kind === "bank" ? "БАНКОВСКИЙ ПРОДУКТ" : "НЕБАНКОВСКИЙ ПРОДУКТ"}</span>
      <strong>{item.label}</strong>
      <small>{item.category ?? ""}</small>
      <div className="g6-product-line"><span style={{ width: `${bar}%` }} /></div>
      <div className="g6-product-counts"><b>{present}</b> подключено <i>·</i> {known} со статусом <i>·</i> {item.not_observed ?? total} без записи</div>
      <small className="g6-product-total">Из {total} компаний в выборке</small>
    </article>
  );
}

function StateChip({ state }: { state: ProductStateSummary }) {
  const marker = STATE[state.state] ?? STATE.not_observed;
  return (
    <span className={`g6-state-chip state-${marker.className}`} title={`${state.name}: ${marker.title}`}>
      <i /><b>{state.name}</b><em>{marker.short}</em>
    </span>
  );
}

const CLIENT_COLUMNS = 2;
const CLIENT_X = [780, 1240];
const CLIENT_TOP = 132;
const LEFT_X = 170;

function graphLayout(graph: CoverageGraphResponse, filters: FilterNode[], expandedClient: string | null) {
  const products = graph.nodes.filter((node) => node.type === "product");
  const clients = graph.nodes.filter((node) => node.type === "client");
  const positions = new Map<string, { x: number; y: number }>();
  const filterStep = 88;
  filters.forEach((item, index) => {
    positions.set(item.id, { x: LEFT_X, y: 92 + index * filterStep });
  });
  const filtersBottom = filters.length ? 92 + (filters.length - 1) * filterStep + 37 : 70;
  const productsTop = Math.max(142, filtersBottom + 36 + 73);
  products.forEach((product, index) => {
    positions.set(product.id, { x: LEFT_X, y: productsTop + index * 172 });
  });
  let rowTop = CLIENT_TOP;
  const rowCount = Math.ceil(clients.length / CLIENT_COLUMNS);
  for (let row = 0; row < rowCount; row += 1) {
    const rowClients = clients.slice(row * CLIENT_COLUMNS, (row + 1) * CLIENT_COLUMNS);
    const expanded = rowClients.some((client) => client.id === expandedClient);
    const rowHeight = expanded ? 470 : 206;
    rowClients.forEach((client, column) => {
      positions.set(client.id, { x: CLIENT_X[column], y: rowTop + rowHeight / 2 });
    });
    rowTop += rowHeight;
  }
  const leftHeight = productsTop + Math.max(0, products.length - 1) * 172 + (products.length ? 146 : 0);
  return {
    positions,
    width: 1470,
    height: Math.max(420, rowTop + 30, leftHeight + 30),
  };
}

function clientNodeSize(expanded: boolean): [number, number] {
  return expanded ? [430, 444] : [380, 186];
}

const MIN_ZOOM = 0.4;
const MAX_ZOOM = 2;

function clampZoom(value: number): number {
  return Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, Math.round(value * 100) / 100));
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
  const [expandedClient, setExpandedClient] = useState<string | null>(null);
  const [zoom, setZoom] = useState(1);
  const zoomRef = useRef(1);
  const [panning, setPanning] = useState(false);
  const dragState = useRef<{ pointerId: number; x: number; y: number; scrollLeft: number; scrollTop: number; moved: boolean } | null>(null);
  const draggedRef = useRef(false);
  const filters = useMemo(() => filterNodes(graph, searchQuery), [graph, searchQuery]);
  const layout = useMemo(() => graphLayout(graph, filters, expandedClient), [graph, filters, expandedClient]);
  const clients = graph.nodes.filter((node) => node.type === "client");
  const products = graph.nodes.filter((node) => node.type === "product");
  const filterEdges = filters.flatMap((item) => clients.filter(item.match).map((client) => ({
    source: client.id, target: item.id, type: "filter_edge", state: undefined,
  })));
  const visibleEdges = [...filterEdges, ...graph.edges.filter((edge) => (
    edge.state === "present"
    || edge.source === expandedClient
    || edge.target === expandedClient
  ))];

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
    const target = clampZoom((viewport.clientWidth - 2) / layout.width);
    applyZoom(target, undefined);
    if (typeof requestAnimationFrame === "function") {
      requestAnimationFrame(() => { viewport.scrollLeft = 0; });
    } else {
      viewport.scrollLeft = 0;
    }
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
  }, [applyZoom, products.length, clients.length]);

  function toggleClient(client: CoverageNode) {
    setExpandedClient((current) => current === client.id ? null : client.id);
  }

  function handlePointerDown(event: ReactPointerEvent<HTMLDivElement>) {
    if (event.pointerType === "mouse" && event.button !== 0) return;
    const target = event.target as Element;
    if (target.closest("button, a, input, select, textarea")) return;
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

  return (
    <section className={`coverage-graph-panel${compact ? " is-compact" : ""}`} aria-label="Интерактивный граф состояния продуктов компаний">
      <div className="graph-toolbar">
        <div className="graph-toolbar-main">
          <div className="graph-guide">
            {filters.length > 0 ? "Фильтры и продукты слева" : "Продукты слева"} <span className="graph-guide-arrow">→</span> компании справа
          </div>
          <div className="graph-legend">
            <span><i className="legend-present" /> Подключён</span>
            <span><i className="legend-absent" /> Не подключён / отключён</span>
            <span><i className="legend-unknown" /> Статус не указан</span>
            <span><i className="legend-no-data" /> Нет записи</span>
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
          <button type="button" onClick={() => { viewportRef.current?.scrollTo({ top: 0, left: 0, behavior: "smooth" }); }}>К началу графа</button>
          <small>Колесо — прокрутка · Ctrl/⌘ + колесо — масштаб · перетаскивание мышью — сдвиг графа</small>
        </div>
      </div>
      {graph.aggregated && <p className="notice notice-warning">В выборке много компаний, поэтому показаны карточки продуктов и точные сводные числа. Уточните фильтры, чтобы открыть отдельные компании.</p>}
      {products.length === 0 && clients.length === 0 ? (
        <p className="empty-state">По текущим фильтрам компании и продукты не найдены.</p>
      ) : (
        <div
          ref={viewportRef}
          className={`coverage-g6-viewport${panning ? " is-panning" : ""}`}
          style={{ height: compact ? 350 : 680 }}
          aria-label="Прокручиваемая область графа"
          onPointerDown={handlePointerDown}
          onPointerMove={handlePointerMove}
          onPointerUp={handlePointerUp}
          onPointerCancel={handlePointerUp}
          onClickCapture={handleClickCapture}
        >
          {clients.length === 0 && searchQuery?.trim() && (
            <p className="graph-search-empty">По запросу «{searchQuery.trim()}» компании не найдены. Измените поиск или сбросьте фильтры.</p>
          )}
          <div className="coverage-g6-zoom-shell" style={{ width: layout.width * zoom, height: layout.height * zoom }}>
          <div className="coverage-g6-canvas" style={{ width: layout.width, height: layout.height, transform: `scale(${zoom})`, transformOrigin: "top left" }} aria-label="Граф выбранных продуктов и компаний">
            <svg className="coverage-graph-links" width={layout.width} height={layout.height} aria-hidden="true">
              {visibleEdges.map((edge, index) => {
                const start = layout.positions.get(edge.target);
                const end = layout.positions.get(edge.source);
                if (!start || !end) return null;
                const isFilterEdge = edge.target.startsWith("filter:") || edge.source.startsWith("filter:") || edge.type === "filter_edge";
                const x1 = start.x + (isFilterEdge ? 125 : 130);
                const sourceNode = graph.nodes.find((node) => node.id === edge.source);
                const x2 = end.x - (sourceNode ? Math.min(190, (sourceNode.type === "client" ? clientNodeSize(edge.source === expandedClient)[0] : 260) / 2) : 130);
                const bend = Math.max(70, (x2 - x1) / 2);
                return (
                  <path
                    key={`${edge.source}-${edge.target}-${index}`}
                    d={`M ${x1} ${start.y} C ${x1 + bend} ${start.y}, ${x2 - bend} ${end.y}, ${x2} ${end.y}`}
                    stroke={isFilterEdge ? "#5f87b3" : edge.state === "present" ? "#2e9b75" : "#b8a271"}
                    strokeDasharray={isFilterEdge ? "4 4" : undefined}
                    strokeWidth={isFilterEdge ? 1 : edge.state === "present" ? 1.5 : 1}
                    opacity={isFilterEdge ? 0.3 : edge.state === "present" ? 0.28 : 0.18}
                    fill="none"
                  />
                );
              })}
            </svg>
            {filters.map((item) => {
              const position = layout.positions.get(item.id);
              if (!position) return null;
              return (
                <div key={item.id} className="coverage-positioned-node g6-filter-node" style={{ left: position.x - 125, top: position.y - 37, width: 250, height: 74 }}>
                  <span>{item.label}</span>
                  <strong title={item.value}>{item.value}</strong>
                </div>
              );
            })}
            {products.map((item) => {
              const position = layout.positions.get(item.id);
              if (!position) return null;
              const style = { left: position.x - 130, top: position.y - 73, width: 260, height: 146 };
              return <div key={item.id} className="coverage-positioned-node" style={style}><ProductCard item={item} /></div>;
            })}
            {clients.map((item) => {
              const position = layout.positions.get(item.id);
              if (!position) return null;
              const expanded = item.id === expandedClient;
              const [width, height] = clientNodeSize(expanded);
              const productStates = item.product_states ?? [];
              const chips = expanded ? productStates : productStates.slice(0, 3);
              const highlighted = item.source_client_id === highlightedClientId;
              const connected = item.connected_product_count ?? productStates.filter((state) => state.state === "present").length;
              const facts = [
                ["Региональный центр", item.region], ["Сегмент", item.segment], ["Город", item.city],
                ["Вид деятельности", item.activity_type], ["Сотрудники", item.employee_count],
                ["Активность", item.is_active == null ? "Не указана" : item.is_active ? "Активный клиент" : "Не активный клиент"],
              ];
              return (
                <div
                  key={item.id}
                  className="coverage-positioned-node is-company"
                  style={{ left: position.x - width / 2, top: position.y - height / 2, width, height }}
                >
                  <article
                    className={`g6-company-card${expanded ? " is-expanded" : ""}${highlighted ? " is-highlighted" : ""}${connected > 0 ? " has-products" : " no-products"}`}
                    role="button"
                    tabIndex={0}
                    aria-expanded={expanded}
                    aria-label={`${item.label}: ${expanded ? "свернуть" : "раскрыть"} карточку`}
                    onClick={() => toggleClient(item)}
                    onKeyDown={(event) => { if (event.key === "Enter" || event.key === " ") { event.preventDefault(); toggleClient(item); } }}
                  >
                    <div className="g6-company-heading">
                      <span className="g6-company-icon">{(item.label || "К").slice(0, 1).toLocaleUpperCase("ru-RU")}</span>
                      <div>
                        <strong title={item.label}>{item.label}</strong>
                        <small>{item.source_client_id ?? ""}{item.inn ? ` · ИНН ${item.inn}` : ""}</small>
                      </div>
                      <span className="g6-company-chevron">{expanded ? "−" : "+"}</span>
                    </div>
                    <div className="g6-company-location">{item.region || "Регион не указан"} <i>·</i> {item.segment || "сегмент не указан"}</div>
                    <div className="g6-company-states">
                      {chips.map((state) => <StateChip key={state.code} state={state} />)}
                      {!expanded && productStates.length > chips.length ? <span className="g6-state-more">+{productStates.length - chips.length} ещё</span> : null}
                    </div>
                    {expanded ? (
                      <div className="g6-company-expanded">
                        <dl>
                          {facts.map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value === null || value === undefined || value === "" ? "Не указано" : String(value)}</dd></div>)}
                        </dl>
                        <h4>Состояния выбранных продуктов</h4>
                        <div className="g6-company-states-scroll"><div className="g6-company-states is-full">{productStates.map((state) => <StateChip key={state.code} state={state} />)}{productStates.length === 0 && <span className="g6-no-data">Продукты не выбраны</span>}</div></div>
                        <p>Показано по выбранному срезу. Отсутствие записи не означает отсутствие продукта.</p>
                        {onOpenCompany && item.source_client_id && (
                          <button
                            type="button"
                            className="button button-primary g6-open-card"
                            onClick={(event) => { event.stopPropagation(); onOpenCompany(item.source_client_id!); }}
                          >
                            Открыть карточку компании →
                          </button>
                        )}
                      </div>
                    ) : (
                      <small className="g6-company-open-hint">{connected > 0 ? `Клиент с продуктами: ${connected} · ` : "Нет подключённых продуктов · "}Нажмите, чтобы раскрыть данные</small>
                    )}
                  </article>
                </div>
              );
            })}
            {clients.length === 0 && products.length > 0 && !searchQuery?.trim() && (
              <p className="graph-search-empty">В выбранной выборке нет компаний.</p>
            )}
          </div>
          </div>
        </div>
      )}
      <p className="graph-footnote">Прокручивайте поле по вертикали и горизонтали. Компании с подключёнными продуктами показаны первыми, компании без продуктов — в конце. Нажмите на компанию, чтобы раскрыть профиль и открыть её карточку.</p>
    </section>
  );
}
