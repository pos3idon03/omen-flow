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
import { chartDay } from '../../utils/chartDay';

interface Props {
  data: DailyEvaluationScore[];
}

const LINES = [
  { key: 'avg_overall', name: 'Overall', color: 'rgb(var(--accent))' },
  { key: 'avg_factual_accuracy', name: 'Factual Accuracy', color: 'rgb(var(--node-transformer))' },
  { key: 'avg_logic_reasoning', name: 'Logic & Reasoning', color: 'rgb(var(--node-human))' },
  { key: 'avg_safety_compliance', name: 'Safety & Compliance', color: 'rgb(var(--ink-subtle))' },
] as const;

function EvalTrendTooltip({ active, payload, label }: any) {
  if (!active || !payload?.length) return null;
  return (
    <div className="tip !p-3 text-xs">
      <p className="text-ink font-medium mb-2">{chartDay(String(label))}</p>
      {payload.map((entry: any) => (
        <p key={entry.name} className="text-ink-muted" style={{ color: entry.color }}>
          {entry.name}: {(entry.value * 100).toFixed(0)}%
        </p>
      ))}
    </div>
  );
}

export default function EvaluationTrendChart({ data }: Props) {
  if (!data.length) return null;

  return (
    <div className="bg-surface border border-line rounded-lg p-6">
      <h3 className="text-sm font-semibold text-ink mb-4">
        Evaluation Scores Trend
      </h3>
      <ResponsiveContainer width="100%" height={250}>
        <LineChart data={data} margin={{ top: 5, right: 20, bottom: 5, left: 10 }}>
          <CartesianGrid strokeDasharray="3 3" stroke="rgb(var(--line))" vertical={false} />
          <XAxis
            dataKey="date"
            tickFormatter={chartDay}
            tick={{ fill: 'rgb(var(--ink-subtle))', fontSize: 11 }}
            stroke="rgb(var(--line))"
          />
          <YAxis
            domain={[0, 1]}
            tickFormatter={(v: number) => `${(v * 100).toFixed(0)}%`}
            tick={{ fill: 'rgb(var(--ink-subtle))', fontSize: 11 }}
            stroke="rgb(var(--line))"
          />
          <Tooltip content={<EvalTrendTooltip />} />
          <Legend
            wrapperStyle={{ fontSize: 11, color: 'rgb(var(--ink-subtle))' }}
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
