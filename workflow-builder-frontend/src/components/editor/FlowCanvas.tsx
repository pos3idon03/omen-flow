import { useCallback, useMemo } from 'react';
import {
  ReactFlow,
  Background,
  Controls,
  MiniMap,
  BackgroundVariant,
} from '@xyflow/react';
import '@xyflow/react/dist/style.css';
import { useCanBuild } from '../../hooks/useRole';
import { useFlowStore } from '../../stores/flowStore';
import { nodeTypes } from './CustomNodes';
import { drawArrows } from '../../utils/flowHelpers';
import { NODE_TYPE_COLORS } from '../../types/node';
import type { NodeType } from '../../types/node';

interface FlowCanvasProps {
  onNodeDoubleClick: (nodeId: string) => void;
}

export default function FlowCanvas({ onNodeDoubleClick }: FlowCanvasProps) {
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
        className="bg-spotify-black"
      >
        <Background
          variant={BackgroundVariant.Dots}
          gap={20}
          size={1}
          color="#282828"
        />
        <Controls
          className="!bg-spotify-darkgray !border-spotify-gray !rounded-lg !shadow-xl
            [&>button]:!bg-spotify-darkgray [&>button]:!border-spotify-gray
            [&>button]:!text-spotify-silver [&>button:hover]:!bg-spotify-gray"
        />
        <MiniMap
          nodeColor={(n) => NODE_TYPE_COLORS[n.type as NodeType]}
          maskColor="rgba(18, 18, 18, 0.8)"
          className="!bg-spotify-darkgray !border-spotify-gray !rounded-lg max-xl:hidden"
        />
      </ReactFlow>
    </div>
  );
}
