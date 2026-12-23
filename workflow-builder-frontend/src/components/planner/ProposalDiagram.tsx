import { useEffect, useMemo, useRef, useState } from 'react';
import { ReactFlow, type Node, type ReactFlowInstance } from '@xyflow/react';
import '@xyflow/react/dist/style.css';
import CanvasTools from '../editor/CanvasTools';
import { nodeTypes } from '../editor/CustomNodes';
import type { Drawn } from '../../utils/proposal';
import RoutedEdge from './RoutedEdge';

interface ProposalDiagramProps extends Drawn {
  selected: string | null;
  onSelect: (id: string | null) => void;
}

const edgeTypes = { routed: RoutedEdge };
/** Below this the names of the steps cannot be read. The button for the overview goes further. */
const READABLE = 0.85;
const EDGE = 24;

/** The top of the workflow in a readable size: as wide as it fits, else with its first step in the middle. */
function topOf({ nodes }: Drawn, width: number) {
  const left = Math.min(...nodes.map((node) => node.position.x));
  const right = Math.max(...nodes.map((node) => node.position.x + (node.width ?? 0)));
  const top = nodes.reduce((a, b) => (b.position.y < a.position.y ? b : a));
  const zoom = Math.min(1, Math.max(READABLE, width / (right - left + 2 * EDGE)));
  const fits = (right - left) * zoom <= width;
  const middle = fits ? (left + right) / 2 : top.position.x + (top.width ?? 100) / 2;
  return { x: width / 2 - middle * zoom, y: EDGE - top.position.y * zoom, zoom };
}

/** A workflow that can be looked at and not changed. It knows nothing of the one in the editor. */
export default function ProposalDiagram({ nodes, edges, selected, onSelect }: ProposalDiagramProps) {
  const [flow, setFlow] = useState<ReactFlowInstance | null>(null);
  const frame = useRef<HTMLDivElement>(null);
  /** The step that was pressed here, which is in sight already. */
  const pressed = useRef<string | null>(null);
  const shown = useMemo<Node[]>(() => nodes.map((node) => ({ ...node, selected: node.id === selected })), [nodes, selected]);

  useEffect(() => {
    if (!flow || !selected || pressed.current === selected) return;
    const isStill = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
    void flow.fitView({ nodes: [{ id: selected }], maxZoom: 0.9, duration: isStill ? 0 : 200 });
  }, [flow, selected]);

  const select = (id: string | null) => {
    pressed.current = id;
    onSelect(id);
  };

  return (
    <div ref={frame} role="group" aria-label="Diagram of the workflow. The list of steps says the same." className="h-full w-full">
      <ReactFlow
        nodes={shown}
        edges={edges}
        nodeTypes={nodeTypes}
        edgeTypes={edgeTypes}
        onInit={(instance) => {
          setFlow(instance);
          void instance.setViewport(topOf({ nodes, edges }, frame.current?.clientWidth ?? 0));
        }}
        onNodeClick={(_, node) => select(node.id)}
        onPaneClick={() => select(null)}
        nodesDraggable={false}
        nodesConnectable={false}
        nodesFocusable={false}
        edgesFocusable={false}
        elementsSelectable={false}
        deleteKeyCode={null}
        panOnScroll
        minZoom={0.1}
        proOptions={{ hideAttribution: true }}
        className="bg-canvas"
      >
        <CanvasTools readOnly />
      </ReactFlow>
    </div>
  );
}
