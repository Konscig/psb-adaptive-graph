import { useMemo, useRef, useState } from "react";
import type { CoverageGraphResponse, CoverageNode, ProductState, ProductStateSummary } from "../../../api/coverage";

const STATE: Record<ProductState, { title: string; short: string; className: string }> = {
  present: { title: "Есть по данным среза", short: "Есть", className: "present" },
  absent: { title: "В срезе указано, что продукт не подключён", short: "Не подключён", className: "absent" },
  disconnected: { title: "Отключён", short: "Отключён", className: "disconnected" },
  unknown: { title: "Запись о продукте есть, но статус не указан", short: "Статус не указан", className: "unknown" },
  not_observed: { title: "Записи о продукте в срезе нет", short: "Нет записи", className: "not-observed" },
};

function escapeHtml(value: unknown) {
  return String(value ?? "").replace(/[&<>"']/g, (character) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", "\"": "&quot;", "'": "&#39;",
  })[character] ?? character);
}

function stateMarkup(state: ProductStateSummary) {
  const marker = STATE[state.state] ?? STATE.not_observed;
  return `<span class="g6-state-chip state-${marker.className}" title="${escapeHtml(state.name)}: ${marker.title}"><i></i><b>${escapeHtml(state.name)}</b><em>${marker.short}</em></span>`;
}

function productMarkup(item: CoverageNode) {
  const total = item.total ?? 0;
  const present = item.present ?? 0;
  const known = item.known_count ?? 0;
  const bar = total ? Math.max(0, Math.min(100, (present / total) * 100)) : 0;
  return `<article class="g6-product-card ${item.kind === "bank" ? "is-bank" : "is-nbs"}">
    <span class="g6-product-kicker">${item.kind === "bank" ? "БАНКОВСКИЙ ПРОДУКТ" : "НЕБАНКОВСКИЙ ПРОДУКТ"}</span>
    <strong>${escapeHtml(item.label)}</strong>
    <small>${escapeHtml(item.category ?? "")}</small>
    <div class="g6-product-line"><span style="width:${bar}%"></span></div>
    <div class="g6-product-counts"><b>${present}</b> подключено <i>·</i> ${known} со статусом <i>·</i> ${item.not_observed ?? total} без записи</div>
    <small class="g6-product-total">Из ${total} компаний в фильтре</small>
  </article>`;
}

function companyMarkup(item: CoverageNode, expanded: boolean, highlighted: boolean) {
  const productStates = item.product_states ?? [];
  const facts = [
    ["Региональный центр", item.region], ["Сегмент", item.segment], ["Город", item.city],
    ["Вид деятельности", item.activity_type], ["Сотрудники", item.employee_count],
    ["Активность", item.is_active == null ? "Не указана" : item.is_active ? "Активный клиент" : "Не активный клиент"],
  ];
  const chips = expanded ? productStates : productStates.slice(0, 4);
  const classes = ["g6-company-card", expanded ? "is-expanded" : "", highlighted ? "is-highlighted" : ""].filter(Boolean).join(" ");
  return `<article class="${classes}" data-company-node="true">
    <div class="g6-company-heading"><span class="g6-company-icon">${escapeHtml((item.label || "К").slice(0, 1).toLocaleUpperCase("ru-RU"))}</span><div><strong title="${escapeHtml(item.label)}">${escapeHtml(item.label)}</strong><small>${escapeHtml(item.source_client_id ?? "")}${item.inn ? ` · ИНН ${escapeHtml(item.inn)}` : ""}</small></div><span class="g6-company-chevron">${expanded ? "−" : "+"}</span></div>
    <div class="g6-company-location">${escapeHtml(item.region || "Регион не указан")} <i>·</i> ${escapeHtml(item.segment || "сегмент не указан")}</div>
    <div class="g6-company-states">${chips.map((state) => stateMarkup(state)).join("")}${!expanded && productStates.length > chips.length ? `<span class="g6-state-more">+${productStates.length - chips.length} ещё</span>` : ""}</div>
    ${expanded ? `<div class="g6-company-expanded"><dl>${facts.map(([label, value]) => `<div><dt>${escapeHtml(label)}</dt><dd>${escapeHtml(value || "Не указано")}</dd></div>`).join("")}</dl><h4>Состояния выбранных продуктов</h4><div class="g6-company-states-scroll"><div class="g6-company-states is-full">${productStates.map((state) => stateMarkup(state)).join("") || "<span class='g6-no-data'>Продукты не выбраны</span>"}</div></div><p>Показано по выбранному срезу. Отсутствие записи не означает отсутствие продукта.</p></div>` : `<small class="g6-company-open-hint">Нажмите, чтобы открыть профиль и все продукты</small>`}
  </article>`;
}

function nodeSize(item: CoverageNode, expanded: boolean) {
  if (item.type === "product") return [260, 146] as [number, number];
  if (item.type === "client") return expanded ? [390, 350] as [number, number] : [310, 184] as [number, number];
  return [240, 150] as [number, number];
}

const PRODUCT_X = 180;
const PRODUCT_TOP = 142;
const PRODUCT_STEP = 172;
const COMPANY_X = [690, 1130];
const COMPANY_TOP = 132;

function companyRowMetrics(clients: CoverageNode[], expandedClient: string | null) {
  const rows = Math.ceil(clients.length / COMPANY_X.length);
  return Array.from({ length: rows }, (_, row) => {
    const expanded = clients.slice(row * COMPANY_X.length, (row + 1) * COMPANY_X.length)
      .some((client) => client.id === expandedClient);
    return expanded ? 380 : 218;
  });
}

function graphCanvasSize(graph: CoverageGraphResponse, expandedClient: string | null) {
  const products = graph.nodes.filter((node) => node.type === "product");
  const clients = graph.nodes.filter((node) => node.type === "client");
  const rows = companyRowMetrics(clients, expandedClient);
  const companyHeight = rows.reduce((total, rowHeight) => total + rowHeight, COMPANY_TOP + 50);
  const productHeight = products.length ? PRODUCT_TOP + (products.length - 1) * PRODUCT_STEP + 146 : 0;
  return {
    width: 1370,
    height: Math.max(620, companyHeight, productHeight + 50),
  };
}

function graphPositions(graph: CoverageGraphResponse, expandedClient: string | null) {
  const positions = new Map<string, { x: number; y: number }>();
  const products = graph.nodes.filter((node) => node.type === "product");
  const clients = graph.nodes.filter((node) => node.type === "client");
  products.forEach((product, index) => positions.set(product.id, { x: PRODUCT_X, y: PRODUCT_TOP + index * PRODUCT_STEP }));

  let rowTop = COMPANY_TOP;
  for (let row = 0; row < Math.ceil(clients.length / COMPANY_X.length); row += 1) {
    const rowClients = clients.slice(row * COMPANY_X.length, (row + 1) * COMPANY_X.length);
    const rowHeight = rowClients.some((client) => client.id === expandedClient) ? 380 : 218;
    rowClients.forEach((client, column) => positions.set(client.id, {
      x: COMPANY_X[column],
      y: rowTop + rowHeight / 2,
    }));
    rowTop += rowHeight;
  }
  return positions;
}

export function CoverageGraph({
  graph,
  highlightedClientId,
  compact = false,
}: {
  graph: CoverageGraphResponse;
  highlightedClientId: string | null;
  selectedGroup?: string;
  onSelectGroup?: (label: string) => void;
  compact?: boolean;
}) {
  const viewportRef = useRef<HTMLDivElement | null>(null);
  const [expandedClient, setExpandedClient] = useState<string | null>(null);
  const canvasSize = useMemo(() => graphCanvasSize(graph, expandedClient), [graph, expandedClient]);
  const positions = useMemo(() => graphPositions(graph, expandedClient), [graph, expandedClient]);
  const visibleEdges = graph.edges.filter((edge) => edge.state === "present" || edge.source === expandedClient || edge.target === expandedClient);

  return (
    <section className={`coverage-graph-panel${compact ? " is-compact" : ""}`} aria-label="Интерактивный граф состояния продуктов компаний">
      <div className="graph-toolbar">
        <div className="graph-toolbar-main">
          <div className="graph-guide"><span className="graph-guide-dot" /> Продукты слева <span className="graph-guide-arrow">→</span> компании справа</div>
          <div className="graph-legend"><span><i className="legend-present" /> Подключён</span><span><i className="legend-absent" /> Не подключён / отключён</span><span><i className="legend-unknown" /> Статус не указан</span><span><i className="legend-no-data" /> Нет записи</span></div>
        </div>
        <div className="graph-viewport-controls" aria-label="Управление масштабом графа">
          <button type="button" onClick={() => { if (viewportRef.current) { viewportRef.current.scrollTo({ top: 0, left: 0, behavior: "smooth" }); } }}>К началу графа</button>
          <small>Масштаб узлов постоянный · прокручивается всё поле</small>
        </div>
      </div>
      {graph.aggregated && <p className="notice notice-warning">В выборке много компаний, поэтому показаны карточки продуктов и точные сводные числа. Уточните фильтры, чтобы открыть отдельные компании.</p>}
      {graph.product_summaries.length === 0 ? (
        <p className="empty-state">По текущим фильтрам продукты не найдены.</p>
      ) : (
        <div ref={viewportRef} className="coverage-g6-viewport" style={{ height: compact ? 350 : 620 }} aria-label="Прокручиваемая область графа">
          <div className="coverage-g6-canvas" style={{ width: canvasSize.width, height: canvasSize.height }} aria-label="Граф выбранных продуктов и компаний">
            <svg className="coverage-graph-links" width={canvasSize.width} height={canvasSize.height} aria-hidden="true">
              {visibleEdges.map((edge, index) => {
                const start = positions.get(edge.target);
                const end = positions.get(edge.source);
                if (!start || !end) return null;
                const x1 = start.x + 130;
                const x2 = end.x - nodeSize(graph.nodes.find((node) => node.id === edge.source)!, edge.source === expandedClient)[0] / 2;
                const bend = Math.max(70, (x2 - x1) / 2);
                return <path key={`${edge.source}-${edge.target}-${index}`} d={`M ${x1} ${start.y} C ${x1 + bend} ${start.y}, ${x2 - bend} ${end.y}, ${x2} ${end.y}`} stroke={edge.state === "present" ? "#2e9b75" : "#b8a271"} strokeWidth={edge.state === "present" ? 1.5 : 1} opacity={edge.state === "present" ? 0.26 : 0.18} fill="none" />;
              })}
            </svg>
            {graph.nodes.map((item) => {
              const position = positions.get(item.id);
              if (!position) return null;
              const expanded = item.id === expandedClient;
              const [width, height] = nodeSize(item, expanded);
              const style = { left: position.x - width / 2, top: position.y - height / 2, width, height };
              if (item.type === "client") return <button key={item.id} className="coverage-positioned-node is-company" type="button" style={style} onClick={() => setExpandedClient(expanded ? null : item.id)} aria-expanded={expanded} aria-label={`${item.label}: ${expanded ? "свернуть" : "раскрыть"} карточку`} dangerouslySetInnerHTML={{ __html: companyMarkup(item, expanded, item.source_client_id === highlightedClientId) }} />;
              return <div key={item.id} className="coverage-positioned-node" style={style} dangerouslySetInnerHTML={{ __html: productMarkup(item) }} />;
            })}
          </div>
        </div>
      )}
      <p className="graph-footnote">Карточки остаются одного размера при любом числе продуктов. Прокручивай поле по вертикали и горизонтали; нажми компанию, чтобы открыть профиль.</p>
    </section>
  );
}
