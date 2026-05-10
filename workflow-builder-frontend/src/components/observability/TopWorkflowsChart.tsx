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
import type { WorkflowUsage } from '../../types/observability';

interface Props {
  data: WorkflowUsage[];
  loading?: boolean;
}

const COLORS = ['#1DB954', '#1ed760', '#4ade80', '#86efac', '#bbf7d0', '#a3e635', '#22d3ee', '#67e8f9', '#a5f3fc', '#34d399'];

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
  const item = payload[0]?.payload as WorkflowUsage | undefined;
  if (!item) return null;
  return (
    <div className="bg-[#282828] border border-[#404040] rounded-lg p-3 text-xs">
      <p className="text-white font-medium mb-1">{label}</p>
      <p className="text-[#b3b3b3]">Tokens: {formatTokens(item.total_tokens)}</p>
      <p className="text-[#b3b3b3]">Runs: {item.run_count}</p>
      {item.total_cost > 0 && (
        <>
          <p className="text-[#b3b3b3]">Cost: {formatCost(item.total_cost)}</p>
          <p className="text-[#b3b3b3] pl-2">Prompt: {formatCost(item.prompt_tokens_cost)}</p>
          <p className="text-[#b3b3b3] pl-2">Completion: {formatCost(item.completion_tokens_cost)}</p>
        </>
      )}
    </div>
  );
}

export default function TopWorkflowsChart({ data, loading }: Props) {
  if (loading) {
    return (
      <div className="bg-spotify-darkgray border border-spotify-gray rounded-lg p-6 flex-1">
        <h3 className="text-sm font-bold text-spotify-white uppercase tracking-wider mb-4">
          Top 10 Workflows
        </h3>
        <div className="flex items-center justify-center py-16">
          <Loader2 className="animate-spin text-spotify-green" size={24} />
        </div>
      </div>
    );
  }

  if (data.length === 0) {
    return (
      <div className="bg-spotify-darkgray border border-spotify-gray rounded-lg p-6 flex-1">
        <h3 className="text-sm font-bold text-spotify-white uppercase tracking-wider mb-4">
          Top 10 Workflows
        </h3>
        <p className="text-spotify-silver text-sm text-center py-8">No data retrieved</p>
      </div>
    );
  }

  return (
    <div className="bg-spotify-darkgray border border-spotify-gray rounded-lg p-6 flex-1">
      <h3 className="text-sm font-bold text-spotify-white uppercase tracking-wider mb-4">
        Top 10 Workflows
      </h3>
      <ResponsiveContainer width="100%" height={Math.max(200, data.length * 50)}>
        <BarChart data={data} layout="vertical" margin={{ top: 5, right: 20, bottom: 5, left: 10 }}>
          <CartesianGrid strokeDasharray="3 3" stroke="#333" horizontal={false} />
          <XAxis
            type="number"
            tickFormatter={formatTokens}
            tick={{ fill: '#a7a7a7', fontSize: 11 }}
            stroke="#333"
          />
          <YAxis
            type="category"
            dataKey="workflow_name"
            width={150}
            tick={{ fill: '#a7a7a7', fontSize: 11 }}
            stroke="#333"
          />
          <Tooltip content={<CustomTooltip />} />
          <Bar dataKey="total_tokens" radius={[0, 4, 4, 0]}>
            {data.map((_, idx) => (
              <Cell key={idx} fill={COLORS[idx % COLORS.length]} />
            ))}
          </Bar>
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}
