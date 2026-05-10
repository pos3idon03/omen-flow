import { useState } from 'react';
import { ChevronRight, ChevronDown } from 'lucide-react';

interface CollapsibleJsonProps {
  data: unknown;
  defaultExpanded?: number;
}

export default function CollapsibleJson({
  data,
  defaultExpanded = 1,
}: CollapsibleJsonProps) {
  return (
    <div className="font-mono text-[11px] leading-relaxed">
      <JsonNode value={data} depth={0} defaultExpanded={defaultExpanded} />
    </div>
  );
}

function JsonNode({
  label,
  value,
  depth,
  defaultExpanded,
  isLast = true,
}: {
  label?: string;
  value: unknown;
  depth: number;
  defaultExpanded: number;
  isLast?: boolean;
}) {
  const [expanded, setExpanded] = useState(depth < defaultExpanded);

  if (value === null) {
    return (
      <div style={{ paddingLeft: depth * 16 }}>
        {label !== undefined && <Key name={label} />}
        <span className="text-orange-400">null</span>
        {!isLast && <Comma />}
      </div>
    );
  }

  if (Array.isArray(value)) {
    if (value.length === 0) {
      return (
        <div style={{ paddingLeft: depth * 16 }}>
          {label !== undefined && <Key name={label} />}
          <span className="text-spotify-silver">{'[]'}</span>
          {!isLast && <Comma />}
        </div>
      );
    }

    return (
      <div>
        <button
          onClick={() => setExpanded((p) => !p)}
          className="flex items-center gap-0.5 hover:bg-spotify-gray/40 rounded px-0.5 -ml-0.5 w-full text-left"
          style={{ paddingLeft: depth * 16 }}
        >
          {expanded ? (
            <ChevronDown size={12} className="text-spotify-silver shrink-0" />
          ) : (
            <ChevronRight size={12} className="text-spotify-silver shrink-0" />
          )}
          {label !== undefined && <Key name={label} />}
          {expanded ? (
            <span className="text-spotify-silver">{'['}</span>
          ) : (
            <span className="text-spotify-silver opacity-60">
              {'['} {value.length} item{value.length !== 1 ? 's' : ''} {']'}
              {!isLast && ','}
            </span>
          )}
        </button>
        {expanded && (
          <>
            {value.map((item, i) => (
              <JsonNode
                key={i}
                value={item}
                depth={depth + 1}
                defaultExpanded={defaultExpanded}
                isLast={i === value.length - 1}
              />
            ))}
            <div style={{ paddingLeft: depth * 16 }}>
              <span className="text-spotify-silver">{']'}</span>
              {!isLast && <Comma />}
            </div>
          </>
        )}
      </div>
    );
  }

  if (typeof value === 'object') {
    const entries = Object.entries(value as Record<string, unknown>);
    if (entries.length === 0) {
      return (
        <div style={{ paddingLeft: depth * 16 }}>
          {label !== undefined && <Key name={label} />}
          <span className="text-spotify-silver">{'{}'}</span>
          {!isLast && <Comma />}
        </div>
      );
    }

    return (
      <div>
        <button
          onClick={() => setExpanded((p) => !p)}
          className="flex items-center gap-0.5 hover:bg-spotify-gray/40 rounded px-0.5 -ml-0.5 w-full text-left"
          style={{ paddingLeft: depth * 16 }}
        >
          {expanded ? (
            <ChevronDown size={12} className="text-spotify-silver shrink-0" />
          ) : (
            <ChevronRight size={12} className="text-spotify-silver shrink-0" />
          )}
          {label !== undefined && <Key name={label} />}
          {expanded ? (
            <span className="text-spotify-silver">{'{'}</span>
          ) : (
            <span className="text-spotify-silver opacity-60">
              {'{'} {entries.length} key{entries.length !== 1 ? 's' : ''} {'}'}
              {!isLast && ','}
            </span>
          )}
        </button>
        {expanded && (
          <>
            {entries.map(([k, v], i) => (
              <JsonNode
                key={k}
                label={k}
                value={v}
                depth={depth + 1}
                defaultExpanded={defaultExpanded}
                isLast={i === entries.length - 1}
              />
            ))}
            <div style={{ paddingLeft: depth * 16 }}>
              <span className="text-spotify-silver">{'}'}</span>
              {!isLast && <Comma />}
            </div>
          </>
        )}
      </div>
    );
  }

  // Primitives
  return (
    <div style={{ paddingLeft: depth * 16 }}>
      {label !== undefined && <Key name={label} />}
      <PrimitiveValue value={value} />
      {!isLast && <Comma />}
    </div>
  );
}

function Key({ name }: { name: string }) {
  return (
    <>
      <span className="text-purple-400">"{name}"</span>
      <span className="text-spotify-silver mr-1">:</span>
    </>
  );
}

function PrimitiveValue({ value }: { value: unknown }) {
  if (typeof value === 'string') {
    return <span className="text-green-400">"{value}"</span>;
  }
  if (typeof value === 'number') {
    return <span className="text-blue-400">{String(value)}</span>;
  }
  if (typeof value === 'boolean') {
    return <span className="text-yellow-400">{String(value)}</span>;
  }
  return <span className="text-spotify-silver">{String(value)}</span>;
}

function Comma() {
  return <span className="text-spotify-silver">,</span>;
}
