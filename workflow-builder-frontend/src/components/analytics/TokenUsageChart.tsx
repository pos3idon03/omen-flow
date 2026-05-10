import {
  ResponsiveContainer,
  BarChart,
  Bar,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  Legend,
} from 'recharts';
import { Loader2 } from 'lucide-react';
import type { TokenUsagePoint } from '../../types/observability';

interface Props {
  data: TokenUsagePoint[];
  loading?: boolean;
}

function formatDate(dateStr: string): string {
  const d = new Date(dateStr);
  return d.toLocaleDateString('en-US', { month: 'short', day: 'numeric' });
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

export default function TokenUsageChart({ data, loading }: Props) {
  if (loading) {
    return (
      <div className="bg-spotify-darkgray border border-spotify-gray rounded-lg p-6">
        <h3 className="text-sm font-bold text-spotify-white uppercase tracking-wider mb-4">
          Token Usage Over Time
        </h3>
        <div className="flex items-center justify-center py-16">
          <Loader2 className="animate-spin text-spotify-green" size={24} />
        </div>
      </div>
    );
  }

  if (data.length === 0) {
    return (
      <div className="bg-spotify-darkgray border border-spotify-gray rounded-lg p-6">
        <h3 className="text-sm font-bold text-spotify-white uppercase tracking-wider mb-4">
          Token Usage Over Time
        </h3>
        <p className="text-spotify-silver text-sm text-center py-8">No data retrieved</p>
      </div>
    );
  }

  return (
    <div className="bg-spotify-darkgray border border-spotify-gray rounded-lg p-6">
      <h3 className="text-sm font-bold text-spotify-white uppercase tracking-wider mb-4">
        Token Usage Over Time
      </h3>
      <ResponsiveContainer width="100%" height={300}>
        <BarChart data={data} margin={{ top: 5, right: 20, bottom: 5, left: 10 }}>
          <CartesianGrid strokeDasharray="3 3" stroke="#333" vertical={false} />
          <XAxis
            dataKey="date"
            tickFormatter={formatDate}
            tick={{ fill: '#a7a7a7', fontSize: 11 }}
            stroke="#333"
          />
          <YAxis
            tickFormatter={formatTokens}
            tick={{ fill: '#a7a7a7', fontSize: 11 }}
            stroke="#333"
          />
          <Tooltip
            contentStyle={{
              backgroundColor: '#282828',
              border: '1px solid #404040',
              borderRadius: '8px',
              fontSize: '12px',
            }}
            labelStyle={{ color: '#fff' }}
            labelFormatter={(label) => formatDate(String(label))}
            formatter={(value, name) => {
              const label = String(name).toLowerCase().includes('prompt') ? 'Prompt' : 'Completion';
              return [formatTokens(Number(value)), label];
            }}
            itemSorter={() => -1}
          />
          <Legend wrapperStyle={{ fontSize: '12px', color: '#b3b3b3' }} />
          <Bar
            dataKey="prompt_tokens"
            name="Prompt Tokens"
            stackId="tokens"
            fill="#6366f1"
            radius={[0, 0, 0, 0]}
          />
          <Bar
            dataKey="completion_tokens"
            name="Completion Tokens"
            stackId="tokens"
            fill="#1DB954"
            radius={[4, 4, 0, 0]}
          />
        </BarChart>
      </ResponsiveContainer>
      {data.some((d) => d.total_cost > 0) && (
        <p className="text-xs text-spotify-lightgray mt-3 text-right">
          Period cost: {formatCost(data.reduce((sum, d) => sum + d.total_cost, 0))}
        </p>
      )}
    </div>
  );
}
