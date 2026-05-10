import { useState, useEffect } from 'react';
import { Clock } from 'lucide-react';

interface RunTimerProps {
  startedAt: number;
}

function formatElapsed(ms: number): string {
  const totalSec = Math.floor(ms / 1000);
  const min = Math.floor(totalSec / 60);
  const sec = totalSec % 60;
  return `${min}:${sec.toString().padStart(2, '0')}`;
}

export default function RunTimer({ startedAt }: RunTimerProps) {
  const [elapsed, setElapsed] = useState(() => Date.now() - startedAt);

  useEffect(() => {
    setElapsed(Date.now() - startedAt);
    const id = setInterval(() => {
      setElapsed(Date.now() - startedAt);
    }, 1000);
    return () => clearInterval(id);
  }, [startedAt]);

  return (
    <span className="inline-flex items-center gap-1 text-[10px] text-spotify-lightgray font-medium tabular-nums">
      <Clock size={10} />
      {formatElapsed(elapsed)}
    </span>
  );
}

export { formatElapsed };
