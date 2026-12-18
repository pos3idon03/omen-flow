import { useId, useRef, useState } from 'react';
import { Plus, X } from 'lucide-react';
import Button from '../shared/Button';
import Input from '../shared/Input';
import { newRow } from '../../utils/toolConnection';
import type { ConnectionProblem, NameValueRow } from '../../utils/toolConnection';

/** Names with secret values: the headers or the environment variables of a tool. A saved value is never shown. */
export default function NameValueRows({
  legend, noun, rows, onChange, enterAgain, invalid,
}: {
  legend: string;
  /** What one row is, for the buttons and labels. */
  noun: string;
  rows: NameValueRow[];
  onChange: (rows: NameValueRow[]) => void;
  /** Why the saved values are needed again. Empty when they are kept. */
  enterAgain: string;
  invalid: ConnectionProblem | null;
}) {
  const id = useId();
  const addRef = useRef<HTMLDivElement>(null);
  const [addedId, setAddedId] = useState<number | null>(null);
  const change = (row: NameValueRow, part: Partial<NameValueRow>) =>
    onChange(rows.map((r) => (r.id === row.id ? { ...r, ...part } : r)));
  const add = () => {
    const row = newRow();
    setAddedId(row.id);
    onChange([...rows, row]);
  };
  const remove = (row: NameValueRow) => {
    onChange(rows.filter((r) => r.id !== row.id));
    // The button that had the focus goes away.
    addRef.current?.querySelector('button')?.focus();
  };

  return (
    <fieldset className="shrink-0 min-w-0">
      <legend className="text-sm text-spotify-silver font-medium">{legend}</legend>
      {rows.map((row, i) => {
        const label = row.name.trim() || `${noun} ${i + 1}`;
        const isInvalid = invalid?.at === row.id;
        const needsValue = row.saved && !row.value && !!enterAgain;
        return (
          <div key={row.id} className="mt-2 grid grid-cols-[minmax(0,1fr)_minmax(0,1fr)_auto] items-center gap-2">
            <Input
              aria-label={`Name of ${noun} ${i + 1}`}
              placeholder="Name"
              value={row.name}
              onChange={(e) => change(row, { name: e.target.value })}
              // A saved value is kept by its name. For another name, add a row.
              readOnly={row.saved}
              title={row.saved ? 'A saved name cannot be changed. Remove the row and add a new one.' : undefined}
              className={`font-mono text-sm ${row.saved ? 'bg-spotify-darkgray' : ''} ${isInvalid ? 'border-spotify-red' : ''}`}
              aria-invalid={isInvalid || undefined}
              autoFocus={row.id === addedId}
              autoComplete="off"
              spellCheck={false}
            />
            <Input
              type="password"
              aria-label={`Value of ${label}`}
              placeholder={needsValue ? 'Enter the value again' : row.saved ? '********' : 'Value'}
              value={row.value}
              onChange={(e) => change(row, { value: e.target.value })}
              className={`text-sm ${isInvalid || needsValue ? 'border-spotify-red' : ''}`}
              aria-invalid={isInvalid || needsValue || undefined}
              aria-describedby={needsValue ? `${id}-again` : undefined}
              autoComplete="new-password"
            />
            <Button type="button" size="sm" variant="ghost" aria-label={`Remove ${label}`} title="Remove" onClick={() => remove(row)}>
              <X size={14} />
            </Button>
          </div>
        );
      })}
      {enterAgain && <p id={`${id}-again`} className="mt-2 text-sm text-spotify-silver break-words">{enterAgain}</p>}
      <div ref={addRef} className="mt-2">
        <Button type="button" size="sm" variant="secondary" onClick={add}><Plus size={12} /> Add {noun}</Button>
      </div>
    </fieldset>
  );
}
