import { useState, useEffect } from 'react';

interface WorkflowProgressBarProps {
  startedAt: number;
  expectedDuration: number;
}

export default function WorkflowProgressBar({
  startedAt,
  expectedDuration,
}: WorkflowProgressBarProps) {
  const [elapsed, setElapsed] = useState(() => Date.now() - startedAt);

  useEffect(() => {
    const id = setInterval(() => setElapsed(Date.now() - startedAt), 500);
    return () => clearInterval(id);
  }, [startedAt]);

  const ratio = Math.min(elapsed / expectedDuration, 1);
  const pct = Math.round(ratio * 100);
  const overdue = elapsed > expectedDuration;

  const barColor = overdue
    ? 'bg-amber-500'
    : ratio > 0.8
      ? 'bg-amber-400'
      : 'bg-spotify-green';

  return (
    <div className="space-y-1">
      <div className="w-full bg-spotify-gray rounded-full h-1 overflow-hidden">
        <div
          className={`${barColor} h-1 rounded-full transition-all duration-500 ease-out`}
          style={{ width: `${overdue ? 100 : pct}%` }}
        />
      </div>
      {overdue && (
        <p className="text-[9px] text-amber-400">
          Taking longer than usual…
        </p>
      )}
    </div>
  );
}
