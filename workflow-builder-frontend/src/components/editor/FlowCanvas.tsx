import { useCallback } from 'react';
import {
  ReactFlow,
  Background,
  Controls,
  MiniMap,
  BackgroundVariant,
  MarkerType,
} from '@xyflow/react';
import '@xyflow/react/dist/style.css';
import { useCanBuild } from '../../hooks/useRole';
import { useFlowStore } from '../../stores/flowStore';
import { nodeTypes } from './CustomNodes';
import { EDGE_COLOR_NORMAL } from '../../utils/flowHelpers';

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
        edges={edges}
        onNodesChange={onNodesChange}
        onEdgesChange={onEdgesChange}
        onConnect={onConnect}
        nodesDraggable={canBuild}
        nodesConnectable={canBuild}
        deleteKeyCode={canBuild ? 'Backspace' : null}
        onNodeClick={handleNodeClick}
        onNodeDoubleClick={handleNodeDoubleClick}
        onPaneClick={handlePaneClick}
        nodeTypes={nodeTypes}
        fitView
        snapToGrid
        snapGrid={[20, 20]}
        defaultEdgeOptions={{
          type: 'default',
          style: { stroke: EDGE_COLOR_NORMAL, strokeWidth: 2 },
          markerEnd: {
            type: MarkerType.ArrowClosed,
            color: EDGE_COLOR_NORMAL,
            width: 20,
            height: 20,
          },
        }}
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
          nodeColor={(n) => {
            const nt = n.type || 'agent';
            const colors: Record<string, string> = {
              agent: '#1DB954',
              supervisor: '#A855F7',
              router: '#3B82F6',
              human: '#F97316',
              transformer: '#14B8A6',
            };
            return colors[nt] || '#1DB954';
          }}
          maskColor="rgba(18, 18, 18, 0.8)"
          className="!bg-spotify-darkgray !border-spotify-gray !rounded-lg max-xl:hidden"
        />
      </ReactFlow>
    </div>
  );
}
