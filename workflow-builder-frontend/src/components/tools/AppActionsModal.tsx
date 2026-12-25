import { useState } from 'react';
import type { AppAction, ConnectedApp } from '../../api/connectedApps';
import Button from '../shared/Button';
import Modal from '../shared/Modal';
import SaveError from '../shared/SaveError';

const KINDS: Record<AppAction['kind'], string> = {
  reads: 'Only reads',
  writes: 'Asks first',
  always_asks: 'Always asks first',
};

interface AppActionsModalProps {
  app: ConnectedApp;
  onClose: () => void;
  onSave: (actions: string[]) => Promise<void>;
}

/** What agents may do in an app. Fewer actions also make each answer of an agent cheaper. */
export default function AppActionsModal({ app, onClose, onSave }: AppActionsModalProps) {
  const [chosen, setChosen] = useState(() => app.actions.filter((a) => a.chosen).map((a) => a.slug));
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');

  const toggle = (slug: string) => setChosen((all) => (all.includes(slug) ? all.filter((s) => s !== slug) : [...all, slug]));
  const save = async () => {
    setSaving(true);
    setError('');
    try {
      await onSave(chosen);
    } catch (err) {
      setError((err as Error).message);
      setSaving(false);
    }
  };

  return (
    <Modal open onClose={onClose} title={app.enabled ? `Actions of ${app.name}` : `Turn on ${app.name}`}>
      <p className="text-sm text-ink-muted">
        Choose what agents may do. Each person connects an account of their own, and an agent uses only the account of whom it works for.
      </p>
      <ul className="mt-4 divide-y divide-line">
        {app.actions.map((action) => (
          <li key={action.slug}>
            <label className="flex min-h-[44px] cursor-pointer items-center gap-3 py-2">
              <input type="checkbox" className="accent-accent" checked={chosen.includes(action.slug)} onChange={() => toggle(action.slug)} />
              <span className="min-w-0 flex-1 text-sm text-ink">{action.label}</span>
              <span className={`shrink-0 text-xs ${action.kind === 'reads' ? 'text-ink-muted' : 'text-warning'}`}>{KINDS[action.kind]}</span>
            </label>
          </li>
        ))}
      </ul>
      <p className="mt-3 text-xs text-ink-muted">
        A builder can let an agent do what &quot;asks first&quot; without a question. What &quot;always asks&quot; cannot be changed.
      </p>
      <div className="mt-3 empty:hidden"><SaveError text={error} /></div>
      <div className="mt-4 flex flex-wrap justify-end gap-2">
        <Button type="button" variant="secondary" onClick={onClose}>Cancel</Button>
        <Button type="button" onClick={() => void save()} disabled={saving || !chosen.length}>
          {saving ? 'Saving...' : app.enabled ? 'Save' : 'Turn on'}
        </Button>
      </div>
    </Modal>
  );
}
