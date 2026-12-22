import { Fragment } from 'react';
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
import { chartDay } from '../../utils/chartDay';
import { cachedShare, formatTokens } from '../../utils/tokens';

interface Props {
  data: TokenUsagePoint[];
  loading?: boolean;
}

function formatCost(n: number): string {
  if (n >= 1) return `$${n.toFixed(2)}`;
  if (n >= 0.01) return `$${n.toFixed(3)}`;
  if (n > 0) return `$${n.toFixed(4)}`;
  return '$0.00';
}

const INDIGO = '#6366f1';
// About 3:1 against the indigo above it. The indigo outline sets it off from the page, where the shade alone is too faint.
const CACHED = { name: 'Cached prompt', fill: '#c7d2fe', stroke: INDIGO };
const COMPLETION = { name: 'Completion', fill: '#1DB954', stroke: '#1DB954' };

const cachedPart = (d: TokenUsagePoint) => Math.min(d.cached_prompt_tokens ?? 0, d.prompt_tokens);
const newPart = (d: TokenUsagePoint) => d.prompt_tokens - cachedPart(d);

function Swatch({ fill, stroke }: { fill: string; stroke: string }) {
  return <span aria-hidden className="inline-block w-2.5 h-2.5 shrink-0 border" style={{ backgroundColor: fill, borderColor: stroke }} />;
}

function PartsTooltip({ active, payload }: { active?: boolean; payload?: readonly { payload?: TokenUsagePoint }[] }) {
  const day = payload?.[0]?.payload;
  if (!active || !day) return null;
  const share = cachedShare(day);
  const rows = [
    ...(share ? [{ ...CACHED, value: `${formatTokens(cachedPart(day))} (${share} of prompt)` }] : []),
    { name: share ? 'New prompt' : 'Prompt', fill: INDIGO, stroke: INDIGO, value: formatTokens(newPart(day)) },
    { ...COMPLETION, value: formatTokens(day.completion_tokens) },
  ];
  return (
    <div className="bg-[#282828] border border-[#404040] rounded-lg p-3 text-xs text-white">
      <p className="font-medium mb-2">{chartDay(day.date)}</p>
      <dl className="grid grid-cols-[auto_auto] gap-x-4 gap-y-1">
        {rows.map(({ name, value, ...colors }) => (
          <Fragment key={name}>
            <dt className="flex items-center gap-2"><Swatch {...colors} />{name}</dt>
            <dd className="text-right">{value}</dd>
          </Fragment>
        ))}
        <dt className="border-t border-[#404040] pt-1 font-medium">Total</dt>
        <dd className="border-t border-[#404040] pt-1 font-medium text-right">
          {formatTokens(day.prompt_tokens + day.completion_tokens)}
        </dd>
      </dl>
    </div>
  );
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

  const hasCached = data.some((d) => cachedPart(d) > 0);
  const prompt = { name: hasCached ? 'New prompt' : 'Prompt', fill: INDIGO, stroke: INDIGO };
  const legend = hasCached ? [CACHED, prompt, COMPLETION] : [prompt, COMPLETION];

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
            tickFormatter={chartDay}
            tick={{ fill: '#a7a7a7', fontSize: 11 }}
            stroke="#333"
          />
          <YAxis
            tickFormatter={formatTokens}
            tick={{ fill: '#a7a7a7', fontSize: 11 }}
            stroke="#333"
          />
          <Tooltip content={<PartsTooltip />} />
          <Legend
            content={() => (
              <ul className="flex flex-wrap justify-center gap-x-4 gap-y-1 text-xs text-spotify-silver">
                {legend.map(({ name, ...colors }) => (
                  <li key={name} className="flex items-center gap-1.5"><Swatch {...colors} />{name}</li>
                ))}
              </ul>
            )}
          />
          {hasCached && <Bar dataKey={cachedPart} {...CACHED} stackId="tokens" />}
          <Bar dataKey={newPart} name={prompt.name} stackId="tokens" fill={INDIGO} />
          <Bar
            dataKey="completion_tokens"
            name={COMPLETION.name}
            stackId="tokens"
            fill={COMPLETION.fill}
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
