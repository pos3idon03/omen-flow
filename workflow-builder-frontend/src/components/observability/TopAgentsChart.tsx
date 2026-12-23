import {
  ResponsiveContainer,
  BarChart,
  Bar,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  Cell,
} from 'recharts';
import { Loader2 } from 'lucide-react';
import type { AgentUsage } from '../../types/observability';

interface Props {
  data: AgentUsage[];
  loading?: boolean;
}

const NODE_TYPE_COLORS: Record<string, string> = {
  agent: 'rgb(var(--node-agent))',
  supervisor: 'rgb(var(--accent))',
  human: 'rgb(var(--node-human))',
};
const DEFAULT_COLOR = 'rgb(var(--ink-subtle))';

function colorForNodeType(nodeType: string): string {
  return NODE_TYPE_COLORS[nodeType] || DEFAULT_COLOR;
}

function formatTokens(n: number): string {
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(1)}M`;
  if (n >= 1_000) return `${(n / 1_000).toFixed(1)}K`;
  return String(n);
}

function formatCost(n: number): string {
  if (n >= 1) return `$${n.toFixed(2)}`;
  if (n >= 0.01) return `$${n.toFixed(3)}`;
  if (n > 0) return `$${n.toFixed(4)}`;
  return '$0.00';
}

function CustomTooltip({ active, payload, label }: any) {
  if (!active || !payload?.length) return null;
  const item = payload[0]?.payload as AgentUsage | undefined;
  if (!item) return null;
  return (
    <div className="tip !p-3 text-xs">
      <p className="text-ink font-medium mb-1">{label}</p>
      {item.node_type && (
        <p className="text-ink-muted capitalize">Type: {item.node_type}</p>
      )}
      <p className="text-ink-muted">Tokens: {formatTokens(item.total_tokens)}</p>
      <p className="text-ink-muted">Runs: {item.run_count}</p>
      {item.total_cost > 0 && (
        <>
          <p className="text-ink-muted">Cost: {formatCost(item.total_cost)}</p>
          <p className="text-ink-muted pl-2">Prompt: {formatCost(item.prompt_tokens_cost)}</p>
          <p className="text-ink-muted pl-2">Completion: {formatCost(item.completion_tokens_cost)}</p>
        </>
      )}
    </div>
  );
}

function Legend({ types }: { types: string[] }) {
  return (
    <div className="flex gap-4 mb-3">
      {types.map((t) => (
        <div key={t} className="flex items-center gap-1.5">
          <span
            className="inline-block w-3 h-3 rounded-sm"
            style={{ backgroundColor: colorForNodeType(t) }}
          />
          <span className="text-xs text-ink-muted capitalize">{t}</span>
        </div>
      ))}
    </div>
  );
}

export default function TopAgentsChart({ data, loading }: Props) {
  const nodeTypes = [...new Set(data.map((d) => d.node_type).filter(Boolean))];

  if (loading) {
    return (
      <div className="bg-surface border border-line rounded-lg p-6 flex-1">
        <h3 className="text-sm font-semibold text-ink mb-4">
          Top 10 Agents
        </h3>
        <div className="flex items-center justify-center py-16">
          <Loader2 className="animate-spin text-accent-ink" size={24} />
        </div>
      </div>
    );
  }

  if (data.length === 0) {
    return (
      <div className="bg-surface border border-line rounded-lg p-6 flex-1">
        <h3 className="text-sm font-semibold text-ink mb-4">
          Top 10 Agents
        </h3>
        <p className="text-ink-muted text-sm text-center py-8">No data retrieved</p>
      </div>
    );
  }

  return (
    <div className="bg-surface border border-line rounded-lg p-6 flex-1">
      <h3 className="text-sm font-semibold text-ink mb-4">
        Top 10 Agents
      </h3>
      {nodeTypes.length > 0 && <Legend types={nodeTypes} />}
      <ResponsiveContainer width="100%" height={Math.max(200, data.length * 50)}>
        <BarChart data={data} layout="vertical" margin={{ top: 5, right: 20, bottom: 5, left: 10 }}>
          <CartesianGrid strokeDasharray="3 3" stroke="rgb(var(--line))" horizontal={false} />
          <XAxis
            type="number"
            tickFormatter={formatTokens}
            tick={{ fill: 'rgb(var(--ink-subtle))', fontSize: 11 }}
            stroke="rgb(var(--line))"
          />
          <YAxis
            type="category"
            dataKey="agent_name"
            width={150}
            tick={{ fill: 'rgb(var(--ink-subtle))', fontSize: 11 }}
            stroke="rgb(var(--line))"
          />
          <Tooltip cursor={{ fill: 'rgb(var(--surface-sunken))' }} content={<CustomTooltip />} />
          <Bar dataKey="total_tokens" radius={[0, 4, 4, 0]}>
            {data.map((item, idx) => (
              <Cell key={idx} fill={colorForNodeType(item.node_type)} />
            ))}
          </Bar>
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}
