import React from 'react';
import { Handle, Position } from '@xyflow/react';
import type { NodeType } from '../../../types/node';
import { NODE_TYPE_COLORS, NODE_TYPE_LABELS } from '../../../types/node';

const SOURCE_HANDLE_STYLE = '!w-3 !h-3 !border-2 !border-green-500 !bg-spotify-node-bg';
const TARGET_HANDLE_STYLE = '!w-3 !h-3 !border-2 !border-spotify-gray !bg-spotify-node-bg';

interface HandleDef {
  type: 'source' | 'target';
  position: Position;
  id: string;
  style?: React.CSSProperties;
}

const SUPERVISOR_HANDLES: HandleDef[] = [
  { type: 'target', position: Position.Top, id: 'target-top' },
  { type: 'source', position: Position.Bottom, id: 'source-bottom', style: { left: '35%' } },
  { type: 'target', position: Position.Bottom, id: 'target-bottom', style: { left: '65%' } },
];

const AGENT_HUMAN_HANDLES: HandleDef[] = [
  { type: 'target', position: Position.Left, id: 'target-left' },
  { type: 'source', position: Position.Right, id: 'source-right' },
  { type: 'target', position: Position.Top, id: 'target-top', style: { left: '35%' } },
  { type: 'source', position: Position.Top, id: 'source-top', style: { left: '65%' } },
  { type: 'target', position: Position.Bottom, id: 'target-bottom', style: { left: '35%' } },
  { type: 'source', position: Position.Bottom, id: 'source-bottom', style: { left: '65%' } },
];

const RAG_HANDLES: HandleDef[] = [
  { type: 'target', position: Position.Top, id: 'target-top', style: { left: '35%' } },
  { type: 'source', position: Position.Top, id: 'source-top', style: { left: '65%' } },
];

const ALL_HANDLES: HandleDef[] = [
  { type: 'target', position: Position.Top, id: 'target-top' },
  { type: 'source', position: Position.Top, id: 'source-top' },
  { type: 'source', position: Position.Left, id: 'source-left' },
  { type: 'target', position: Position.Left, id: 'target-left' },
  { type: 'source', position: Position.Right, id: 'source-right' },
  { type: 'target', position: Position.Right, id: 'target-right' },
  { type: 'source', position: Position.Bottom, id: 'source-bottom' },
  { type: 'target', position: Position.Bottom, id: 'target-bottom' },
];

const VERTICAL_FLOW_HANDLES: HandleDef[] = [
  { type: 'target', position: Position.Top, id: 'target-top' },
  { type: 'source', position: Position.Bottom, id: 'source-bottom' },
];

const HANDLE_MAP: Partial<Record<NodeType, HandleDef[]>> = {
  supervisor: SUPERVISOR_HANDLES,
  agent: AGENT_HUMAN_HANDLES,
  human: AGENT_HUMAN_HANDLES,
  rag: RAG_HANDLES,
  document_ingestion: VERTICAL_FLOW_HANDLES,
};

interface BaseNodeProps {
  nodeType: NodeType;
  icon: React.ReactNode;
  label: string;
  description?: string;
  selected?: boolean;
  badges?: string[];
}

export default function BaseNode({
  nodeType,
  icon,
  label,
  description,
  selected,
  badges,
}: BaseNodeProps) {
  const color = NODE_TYPE_COLORS[nodeType];
  const typeLabel = NODE_TYPE_LABELS[nodeType];
  const handles = HANDLE_MAP[nodeType] ?? ALL_HANDLES;

  return (
    <>
      {handles.map((h) => (
        <Handle
          key={h.id}
          type={h.type}
          position={h.position}
          id={h.id}
          style={h.style}
          className={h.type === 'source' ? SOURCE_HANDLE_STYLE : TARGET_HANDLE_STYLE}
        />
      ))}
      <div
        className={`bg-spotify-node-bg rounded-lg border-2 min-w-[180px] max-w-[220px] shadow-sm
          transition-shadow duration-150 ${selected ? 'shadow-lg shadow-spotify-green/20' : ''}`}
        style={{ borderColor: color }}
      >
        <div
          className="flex items-center gap-2 px-3 py-2 rounded-t-md"
          style={{ backgroundColor: `${color}15` }}
        >
          <span style={{ color }}>{icon}</span>
          <span className="text-[10px] font-bold uppercase tracking-wider" style={{ color }}>
            {typeLabel}
          </span>
        </div>
        <div className="px-3 py-2">
          <p className="text-sm font-semibold text-spotify-white truncate">{label}</p>
          {description && (
            <p className="text-[11px] text-spotify-silver mt-0.5 line-clamp-2">{description}</p>
          )}
          {badges && badges.length > 0 && (
            <div className="flex flex-wrap gap-1 mt-1.5">
              {badges.map((b) => (
                <span
                  key={b}
                  className="text-[9px] px-1.5 py-0.5 rounded-full bg-spotify-gray text-spotify-silver"
                >
                  {b}
                </span>
              ))}
            </div>
          )}
        </div>
      </div>
    </>
  );
}
