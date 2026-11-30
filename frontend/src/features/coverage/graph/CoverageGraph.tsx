import { useEffect, useMemo, useRef, useState, type PointerEvent, type WheelEvent } from "react";
import {
  forceCenter,
  forceLink,
  forceManyBody,
  forceSimulation,
  forceX,
  forceY,
  type SimulationLinkDatum,
  type SimulationNodeDatum,
} from "d3-force";
import type { CoverageGraphResponse, CoverageNode } from "../../../api/coverage";

type PositionedNode = CoverageNode & SimulationNodeDatum;
type PositionedLink = SimulationLinkDatum<PositionedNode> & { type: string };
type Position = { id: string; x: number; y: number };
const WIDTH = 900;
const HEIGHT = 500;

const STATE_CUES: Record<string, string> = {
  present: "✓",
  absent: "−",
  disconnected: "↘",
  unknown: "?",
};

function calculateLayout(graph: CoverageGraphResponse): Position[] {
  const nodes: PositionedNode[] = graph.nodes.map((node) => ({ ...node }));
  const links: PositionedLink[] = graph.edges.map((edge) => ({ ...edge }));
  const simulation = forceSimulation<PositionedNode>(nodes)
    .force("charge", forceManyBody<PositionedNode>().strength(-110))
    .force("link", forceLink<PositionedNode, PositionedLink>(links).id((node) => node.id).distance(100))
    .force("center", forceCenter<PositionedNode>(WIDTH / 2, HEIGHT / 2))
    .force("x", forceX<PositionedNode>(WIDTH / 2).strength(0.035))
    .force("y", forceY<PositionedNode>(HEIGHT / 2).strength(0.035))
    .stop();
  for (let tick = 0; tick < 150; tick += 1) simulation.tick();
  return nodes.map((node) => ({ id: node.id, x: node.x ?? WIDTH / 2, y: node.y ?? HEIGHT / 2 }));
}

export function CoverageGraph({
  graph,
  highlightedClientId,
}: {
  graph: CoverageGraphResponse;
  highlightedClientId: string | null;
}) {
  const [positions, setPositions] = useState<Position[]>([]);
  const [zoom, setZoom] = useState(1);
  const [pan, setPan] = useState({ x: 0, y: 0 });
  const [dragging, setDragging] = useState(false);
  const dragOrigin = useRef<{ x: number; y: number } | null>(null);
  const positionById = useMemo(() => new Map(positions.map((position) => [position.id, position])), [positions]);

  useEffect(() => {
    if (graph.nodes.length > 200) {
      const layoutWorker = new Worker(new URL("./layout.worker.ts", import.meta.url), { type: "module" });
      layoutWorker.onmessage = (event: MessageEvent<Position[]>) => setPositions(event.data);
      layoutWorker.postMessage({
        nodes: graph.nodes.map(({ id, type }) => ({ id, type })),
        edges: graph.edges.map(({ source, target }) => ({ source, target })),
        width: WIDTH,
        height: HEIGHT,
      });
      return () => layoutWorker.terminate();
    }
    setPositions(calculateLayout(graph));
    return undefined;
  }, [graph]);

  function pointerDown(event: PointerEvent<SVGSVGElement>) {
    dragOrigin.current = { x: event.clientX - pan.x, y: event.clientY - pan.y };
    setDragging(true);
    event.currentTarget.setPointerCapture(event.pointerId);
  }

  function pointerMove(event: PointerEvent<SVGSVGElement>) {
    if (dragOrigin.current) {
      setPan({ x: event.clientX - dragOrigin.current.x, y: event.clientY - dragOrigin.current.y });
    }
  }

  function pointerUp() {
    dragOrigin.current = null;
    setDragging(false);
  }

  function wheel(event: WheelEvent<SVGSVGElement>) {
    event.preventDefault();
    setZoom((current) => Math.max(0.55, Math.min(2.4, current + (event.deltaY < 0 ? 0.1 : -0.1))));
  }

  const links = graph.edges.flatMap((edge, index) => {
    const source = positionById.get(edge.source);
    const target = positionById.get(edge.target);
    return source && target ? [{ ...edge, source, target, key: `${edge.type}-${index}` }] : [];
  });

  return (
    <section className="graph-card" aria-labelledby="graph-title">
      <div className="graph-heading">
        <div>
          <h3 id="graph-title">Граф покрытия</h3>
          <p>Цвет и знак вместе показывают состояние ДМС. Связь с ДМС есть только при подтверждённом подключении.</p>
        </div>
        <div className="graph-controls" aria-label="Масштаб графа">
          <button type="button" aria-label="Увеличить граф" onClick={() => setZoom((value) => Math.min(2.4, value + 0.15))}>+</button>
          <button type="button" aria-label="Уменьшить граф" onClick={() => setZoom((value) => Math.max(0.55, value - 0.15))}>−</button>
          <button type="button" onClick={() => { setZoom(1); setPan({ x: 0, y: 0 }); }}>Сбросить</button>
        </div>
      </div>
      {graph.aggregated && <p className="notice notice-warning">Показаны агрегированные группы: число узлов графа превышает 2 000. Точные сводные числа и поиск доступны.</p>}
      <svg
        className={`coverage-graph${dragging ? " is-dragging" : ""}`}
        viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
        role="img"
        aria-labelledby="graph-title graph-description"
        onPointerDown={pointerDown}
        onPointerMove={pointerMove}
        onPointerUp={pointerUp}
        onPointerCancel={pointerUp}
        onWheel={wheel}
      >
        <desc id="graph-description">Интерактивный граф синтетических клиентов, групп и состояний ДМС.</desc>
        <g transform={`translate(${pan.x} ${pan.y}) scale(${zoom})`}>
          {links.map((link) => (
            <line
              key={link.key}
              x1={link.source.x}
              y1={link.source.y}
              x2={link.target.x}
              y2={link.target.y}
              className={`graph-edge graph-edge-${link.type}`}
              aria-label={link.type === "uses_product" ? "Подтверждённое подключение ДМС" : "Принадлежность к группе"}
            />
          ))}
          {graph.nodes.map((node) => {
            const point = positionById.get(node.id);
            if (!point) return null;
            const stateCue = node.dms_state ? STATE_CUES[node.dms_state] : "";
            const isHighlighted = Boolean(highlightedClientId && node.source_client_id === highlightedClientId);
            return (
              <g
                key={node.id}
                className={`graph-node graph-node-${node.type}${node.dms_state ? ` state-${node.dms_state}` : ""}${isHighlighted ? " is-highlighted" : ""}`}
                transform={`translate(${point.x} ${point.y})`}
                tabIndex={0}
                role="group"
                aria-label={`${node.label}${node.source_client_id ? `, ${node.source_client_id}` : ""}${node.dms_state ? `, ${node.dms_state}` : ""}`}
              >
                <circle r={node.type === "client" ? 17 : node.type === "product" ? 21 : 24} />
                {stateCue && <text className="graph-state-cue" y="5">{stateCue}</text>}
                <text className="graph-node-label" y={node.type === "client" ? 30 : 38}>{node.label.length > 23 ? `${node.label.slice(0, 21)}…` : node.label}</text>
              </g>
            );
          })}
        </g>
      </svg>
      <p className="graph-footnote">Перемещайте граф перетаскиванием, масштабируйте колесом или кнопками.</p>
    </section>
  );
}
