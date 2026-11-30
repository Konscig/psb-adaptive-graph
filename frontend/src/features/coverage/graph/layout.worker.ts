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

type WorkerNode = SimulationNodeDatum & { id: string; type: string };
type WorkerLink = SimulationLinkDatum<WorkerNode>;
type LayoutRequest = {
  nodes: Array<{ id: string; type: string }>;
  edges: Array<{ source: string; target: string }>;
  width: number;
  height: number;
};

const worker = self as unknown as Worker;

worker.onmessage = (event: MessageEvent<LayoutRequest>) => {
  const { nodes: inputNodes, edges, width, height } = event.data;
  const nodes: WorkerNode[] = inputNodes.map((node) => ({ ...node }));
  const links: WorkerLink[] = edges.map((edge) => ({ source: edge.source, target: edge.target }));
  const simulation = forceSimulation<WorkerNode>(nodes)
    .force("charge", forceManyBody<WorkerNode>().strength(-95))
    .force("link", forceLink<WorkerNode, WorkerLink>(links).id((node) => node.id).distance(100))
    .force("center", forceCenter<WorkerNode>(width / 2, height / 2))
    .force("x", forceX<WorkerNode>(width / 2).strength(0.04))
    .force("y", forceY<WorkerNode>(height / 2).strength(0.04))
    .stop();
  for (let tick = 0; tick < 240; tick += 1) simulation.tick();
  worker.postMessage(nodes.map((node) => ({ id: node.id, x: node.x ?? width / 2, y: node.y ?? height / 2 })));
};
