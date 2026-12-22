import React from 'react';
import { Handle, Position } from '@xyflow/react';
import type { NodeType } from '../../../types/node';
import { NODE_TYPE_COLORS, NODE_TYPE_LABELS } from '../../../types/node';

const SOURCE_HANDLE_STYLE = '!w-3 !h-3 !border-2 !bg-spotify-node-bg';
const TARGET_HANDLE_STYLE = '!w-3 !h-3 !border-2 !border-spotify-line !bg-spotify-node-bg';

export interface SourceHandle {
  position: Position;
  id: string;
  label?: string;
  style?: React.CSSProperties;
  className?: string;
  connectable?: boolean;
}

/** Arrows come in at the top or a side, and leave at the bottom or the right. */
const TARGETS = [
  { position: Position.Top, id: 'target-top' },
  { position: Position.Left, id: 'target-left' },
  { position: Position.Right, id: 'target-right', style: { top: '30%' } },
];

const SOURCES: SourceHandle[] = [
  { position: Position.Bottom, id: 'source-bottom' },
  { position: Position.Right, id: 'source-right', style: { top: '70%' } },
];

interface BaseNodeProps {
  nodeType: NodeType;
  icon: React.ReactNode;
  label: string;
  description?: string;
  selected?: boolean;
  badges?: string[];
  sources?: SourceHandle[];
  children?: React.ReactNode;
}

export default function BaseNode({
  nodeType,
  icon,
  label,
  description,
  selected,
  badges,
  sources = SOURCES,
  children,
}: BaseNodeProps) {
  const color = NODE_TYPE_COLORS[nodeType];
  const typeLabel = NODE_TYPE_LABELS[nodeType];

  return (
    <>
      {TARGETS.map((h) => (
        <Handle key={h.id} type="target" position={h.position} id={h.id} style={h.style} className={TARGET_HANDLE_STYLE} />
      ))}
      {sources.map((h) => (
        <Handle
          key={h.id}
          type="source"
          position={h.position}
          id={h.id}
          style={h.style}
          title={h.label}
          isConnectable={h.connectable}
          className={`${SOURCE_HANDLE_STYLE} ${h.className ?? '!border-green-500'}`}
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
        {children}
      </div>
    </>
  );
}
