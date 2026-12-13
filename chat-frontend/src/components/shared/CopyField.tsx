import { useId, useRef, useState } from 'react';
import { Check, Copy } from 'lucide-react';
import Button from './Button';

interface CopyFieldProps {
  label: string;
  value: string;
  hint?: string;
}

export default function CopyField({ label, value, hint }: CopyFieldProps) {
  const id = useId();
  const inputRef = useRef<HTMLInputElement>(null);
  const [status, setStatus] = useState('');

  const copy = async () => {
    try {
      // Missing on plain http: the call then throws and the text is selected instead.
      await navigator.clipboard.writeText(value);
      setStatus('Copied');
    } catch {
      inputRef.current?.focus();
      inputRef.current?.select();
      setStatus('Press Ctrl+C or Cmd+C to copy.');
    }
  };

  return (
    <div className="flex flex-col gap-1.5">
      <label htmlFor={id} className="text-sm text-spotify-silver font-medium">{label}</label>
      <div className="flex items-center gap-2">
        <input
          ref={inputRef}
          id={id}
          readOnly
          value={value}
          onFocus={(e) => e.target.select()}
          className="spotify-input flex-1 min-w-0 font-mono text-xs"
        />
        <Button type="button" size="sm" variant="secondary" className="min-h-[44px] md:min-h-0" onClick={copy} aria-label={`Copy ${label}`}>
          {status === 'Copied' ? <Check size={12} /> : <Copy size={12} />} Copy
        </Button>
      </div>
      <p role="status" className="text-xs text-spotify-silver empty:hidden">{status}</p>
      {hint && <p className="text-xs text-spotify-silver">{hint}</p>}
    </div>
  );
}
