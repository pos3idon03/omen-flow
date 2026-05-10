import {
  ResponsiveContainer,
  LineChart,
  Line,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  Legend,
} from 'recharts';
import type { DailyEvaluationScore } from '../../types/observability';

interface Props {
  data: DailyEvaluationScore[];
}

const LINES = [
  { key: 'avg_overall', name: 'Overall', color: '#1DB954' },
  { key: 'avg_factual_accuracy', name: 'Factual Accuracy', color: '#3B82F6' },
  { key: 'avg_logic_reasoning', name: 'Logic & Reasoning', color: '#F59E0B' },
  { key: 'avg_safety_compliance', name: 'Safety & Compliance', color: '#8B5CF6' },
] as const;

function formatDate(dateStr: string): string {
  const d = new Date(dateStr);
  return d.toLocaleDateString('en-US', { month: 'short', day: 'numeric' });
}

function EvalTrendTooltip({ active, payload, label }: any) {
  if (!active || !payload?.length) return null;
  return (
    <div className="bg-[#282828] border border-[#404040] rounded-lg p-3 text-xs">
      <p className="text-white font-medium mb-2">{formatDate(String(label))}</p>
      {payload.map((entry: any) => (
        <p key={entry.name} className="text-[#b3b3b3]" style={{ color: entry.color }}>
          {entry.name}: {(entry.value * 100).toFixed(0)}%
        </p>
      ))}
    </div>
  );
}

export default function EvaluationTrendChart({ data }: Props) {
  if (!data.length) return null;

  return (
    <div className="bg-spotify-darkgray border border-spotify-gray rounded-lg p-6">
      <h3 className="text-sm font-bold text-spotify-white uppercase tracking-wider mb-4">
        Evaluation Scores Trend
      </h3>
      <ResponsiveContainer width="100%" height={250}>
        <LineChart data={data} margin={{ top: 5, right: 20, bottom: 5, left: 10 }}>
          <CartesianGrid strokeDasharray="3 3" stroke="#333" vertical={false} />
          <XAxis
            dataKey="date"
            tickFormatter={formatDate}
            tick={{ fill: '#a7a7a7', fontSize: 11 }}
            stroke="#333"
          />
          <YAxis
            domain={[0, 1]}
            tickFormatter={(v: number) => `${(v * 100).toFixed(0)}%`}
            tick={{ fill: '#a7a7a7', fontSize: 11 }}
            stroke="#333"
          />
          <Tooltip content={<EvalTrendTooltip />} />
          <Legend
            wrapperStyle={{ fontSize: 11, color: '#a7a7a7' }}
          />
          {LINES.map((line) => (
            <Line
              key={line.key}
              type="monotone"
              dataKey={line.key}
              name={line.name}
              stroke={line.color}
              strokeWidth={2}
              dot={{ r: 3 }}
              activeDot={{ r: 5 }}
            />
          ))}
        </LineChart>
      </ResponsiveContainer>
    </div>
  );
}
