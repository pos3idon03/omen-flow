import { useCallback, useMemo } from 'react';
import {
  ReactFlow,
  MiniMap,
} from '@xyflow/react';
import '@xyflow/react/dist/style.css';
import { useCanBuild } from '../../hooks/useRole';
import { useFlowStore } from '../../stores/flowStore';
import CanvasTools from './CanvasTools';
import { nodeTypes } from './CustomNodes';
import { drawArrows } from '../../utils/flowHelpers';
import { NODE_TYPE_COLORS } from '../../types/node';
import type { NodeType } from '../../types/node';

interface FlowCanvasProps {
  onNodeDoubleClick: (nodeId: string) => void;
  /** Without the small map, which would cover too much of a narrow canvas. */
  isNarrow?: boolean;
}

export default function FlowCanvas({ onNodeDoubleClick, isNarrow }: FlowCanvasProps) {
  const canBuild = useCanBuild();
  const nodes = useFlowStore((s) => s.nodes);
  const edges = useFlowStore((s) => s.edges);
  const onNodesChange = useFlowStore((s) => s.onNodesChange);
  const onEdgesChange = useFlowStore((s) => s.onEdgesChange);
  const onConnect = useFlowStore((s) => s.onConnect);
  const selectNode = useFlowStore((s) => s.selectNode);

  const arrows = useMemo(() => drawArrows(nodes, edges), [nodes, edges]);

  const handleNodeClick = useCallback(
    (_: React.MouseEvent, node: { id: string }) => {
      selectNode(node.id);
    },
    [selectNode]
  );

  const handleNodeDoubleClick = useCallback(
    (_: React.MouseEvent, node: { id: string }) => {
      onNodeDoubleClick(node.id);
    },
    [onNodeDoubleClick]
  );

  const handlePaneClick = useCallback(() => {
    selectNode(null);
  }, [selectNode]);

  return (
    <div className="flex-1 h-full">
      <ReactFlow
        nodes={nodes}
        edges={arrows}
        onNodesChange={onNodesChange}
        onEdgesChange={onEdgesChange}
        onConnect={onConnect}
        nodesDraggable={canBuild}
        nodesConnectable={canBuild}
        deleteKeyCode={canBuild ? 'Backspace' : null}
        // Backspace removes arrows only: a step is deleted with the button of its panel, which also deletes it on the server.
        onBeforeDelete={async ({ nodes: steps }) => steps.length === 0}
        onNodeClick={handleNodeClick}
        onNodeDoubleClick={handleNodeDoubleClick}
        onPaneClick={handlePaneClick}
        nodeTypes={nodeTypes}
        fitView
        snapToGrid
        snapGrid={[20, 20]}
        proOptions={{ hideAttribution: true }}
        className="bg-canvas"
      >
        <CanvasTools />
        {!isNarrow && (
          <MiniMap
            nodeColor={(n) => NODE_TYPE_COLORS[n.type as NodeType]}
            maskColor="rgb(var(--surface-sunken) / 0.8)"
            bgColor="rgb(var(--surface))"
            className="!bg-surface !border-line !rounded-lg max-xl:hidden"
          />
        )}
      </ReactFlow>
    </div>
  );
}
