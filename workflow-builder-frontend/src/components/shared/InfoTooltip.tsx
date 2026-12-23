import { useState, useRef, useEffect } from 'react';
import { Info } from 'lucide-react';
import Pop from './Pop';

interface InfoTooltipProps {
  text: string;
  size?: number;
}

export default function InfoTooltip({ text, size = 14 }: InfoTooltipProps) {
  const [visible, setVisible] = useState(false);
  const [position, setPosition] = useState<'bottom' | 'top'>('bottom');
  const iconRef = useRef<HTMLSpanElement>(null);

  useEffect(() => {
    if (!visible || !iconRef.current) return;
    const rect = iconRef.current.getBoundingClientRect();
    const spaceBelow = window.innerHeight - rect.bottom;
    setPosition(spaceBelow < 160 ? 'top' : 'bottom');
  }, [visible]);

  return (
    <span
      ref={iconRef}
      className="relative inline-flex items-center ml-1"
      onMouseEnter={() => setVisible(true)}
      onMouseLeave={() => setVisible(false)}
    >
      <Info
        size={size}
        className="text-ink-subtle hover:text-accent-ink transition-colors cursor-help"
      />
      {visible && (
        <Pop
          className={`tip absolute w-64 px-3 py-2 font-normal leading-relaxed text-ink-muted whitespace-pre-line
            ${position === 'bottom' ? 'top-full mt-1.5' : 'bottom-full mb-1.5'} left-1/2 -translate-x-1/2`}
        >
          {text}
        </Pop>
      )}
    </span>
  );
}
