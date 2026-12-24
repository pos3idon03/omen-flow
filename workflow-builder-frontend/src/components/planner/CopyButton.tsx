import { useState } from 'react';
import { Check, Copy } from 'lucide-react';
import { visibleParts } from '../../utils/visibleText';
import Button from '../shared/Button';

/** Copies a text of any length. Where the browser does not allow that, it shows the text to mark. */
export default function CopyButton({ text, describedBy }: { text: string; describedBy: string }) {
  const [status, setStatus] = useState<'' | 'copied' | 'refused'>('');

  const copy = async () => {
    try {
      // Missing on plain http: the call then throws.
      await navigator.clipboard.writeText(text);
      setStatus('copied');
    } catch {
      setStatus('refused');
    }
  };

  const hidden = status ? visibleParts(text).filter(({ mark }) => mark).length : 0;
  const withHidden = hidden ? `, with ${hidden} ${hidden === 1 ? 'character' : 'characters'} that cannot be seen` : '';

  return (
    <>
      <Button size="sm" variant="secondary" onClick={copy} aria-describedby={describedBy}>
        {status === 'copied' ? <Check size={12} aria-hidden /> : <Copy size={12} aria-hidden />} Copy
      </Button>
      <span role="status" className="text-xs text-ink-muted empty:hidden">
        {status === 'copied' && `Copied${withHidden}`}
        {status === 'refused' && `Press Ctrl+C or Cmd+C to copy${withHidden}.`}
      </span>
      {status === 'refused' && (
        <textarea
          autoFocus
          readOnly
          aria-label="Text to copy"
          value={text}
          rows={3}
          onFocus={(e) => e.target.select()}
          className="field basis-full resize-y font-mono text-xs"
        />
      )}
    </>
  );
}
