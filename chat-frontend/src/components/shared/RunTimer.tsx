import { useState, useEffect } from 'react';
import { Clock } from 'lucide-react';
import { formatElapsed } from '../../utils/runProgress';

interface RunTimerProps {
  startedAt: number;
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
      <Clock size={10} aria-hidden />
      {formatElapsed(elapsed)}
    </span>
  );
}
