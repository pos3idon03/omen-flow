import { getConfidenceLabel } from '../../../utils/nodeLabels';

interface ConfidenceGaugeProps {
  score: number;
}

const ARC_RADIUS = 40;
const ARC_STROKE = 6;
const ARC_CENTER_X = 50;
const ARC_CENTER_Y = 45;

function describeArc(startAngle: number, endAngle: number): string {
  const startRad = (Math.PI * startAngle) / 180;
  const endRad = (Math.PI * endAngle) / 180;
  const x1 = ARC_CENTER_X + ARC_RADIUS * Math.cos(startRad);
  const y1 = ARC_CENTER_Y + ARC_RADIUS * Math.sin(startRad);
  const x2 = ARC_CENTER_X + ARC_RADIUS * Math.cos(endRad);
  const y2 = ARC_CENTER_Y + ARC_RADIUS * Math.sin(endRad);
  const largeArc = endAngle - startAngle > 180 ? 1 : 0;
  return `M ${x1} ${y1} A ${ARC_RADIUS} ${ARC_RADIUS} 0 ${largeArc} 1 ${x2} ${y2}`;
}

export default function ConfidenceGauge({ score }: ConfidenceGaugeProps) {
  const pct = Math.max(0, Math.min(1, score));
  const { label, level } = getConfidenceLabel(pct);
  const endAngle = 180 + pct * 180;

  const colorMap = {
    high: 'rgb(var(--success))',
    medium: 'rgb(var(--warning))',
    low: 'rgb(var(--danger))',
  } as const;
  const color = colorMap[level];

  return (
    <div className="flex flex-col items-center gap-1">
      <svg viewBox="0 0 100 55" className="w-24 h-auto">
        <path
          d={describeArc(180, 360)}
          fill="none"
          stroke="currentColor"
          strokeWidth={ARC_STROKE}
          className="text-line"
          strokeLinecap="round"
        />
        {pct > 0 && (
          <path
            d={describeArc(180, endAngle)}
            fill="none"
            stroke={color}
            strokeWidth={ARC_STROKE}
            strokeLinecap="round"
            className="transition-all duration-700 ease-out"
          />
        )}
        <text
          x={ARC_CENTER_X}
          y={ARC_CENTER_Y - 2}
          textAnchor="middle"
          className="fill-ink"
          fontSize="14"
          fontWeight="bold"
        >
          {Math.round(pct * 100)}%
        </text>
      </svg>
      <span
        className="text-xs font-semibold"
        style={{ color }}
      >
        {label}
      </span>
    </div>
  );
}
