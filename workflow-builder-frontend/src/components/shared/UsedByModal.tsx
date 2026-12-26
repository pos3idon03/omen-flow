import { useEffect, useState } from 'react';
import { Loader2 } from 'lucide-react';
import { Link } from 'react-router-dom';
import type { AgentUse, Uses } from '../../types/uses';
import type { LinkState } from '../../utils/promptLink';
import Modal from './Modal';

const STATES: Record<LinkState | 'follows', { label: string; className: string }> = {
  follows: { label: 'Always the newest', className: 'bg-success-soft text-success' },
  current: { label: 'Up to date', className: 'bg-success-soft text-success' },
  behind: { label: 'Older version', className: 'bg-warning-soft text-warning' },
  changed: { label: 'Changed there', className: 'bg-surface-sunken text-ink-muted' },
  behind_and_changed: { label: 'Older version, changed there', className: 'bg-warning-soft text-warning' },
  differs: { label: 'Differs', className: 'bg-warning-soft text-warning' },
};

function Use({ to, title, state }: { to: string; title: string; state: AgentUse['state'] }) {
  return (
    <li className="flex flex-wrap items-center justify-between gap-2 border-b border-line py-2 last:border-0">
      <Link to={to} className="min-w-0 break-words text-sm text-accent-ink hover:underline">{title}</Link>
      {state && (
        <span className={`rounded px-1.5 py-0.5 text-xs font-semibold ${STATES[state].className}`}>{STATES[state].label}</span>
      )}
    </li>
  );
}

interface UsedByModalProps {
  /** Of the prompt, the skill or the agent. */
  name: string;
  load: () => Promise<Uses>;
  /** What a change of it means for those who use it. */
  note: string;
  onClose: () => void;
}

/** Mounted while it is open, once for each thing. */
export default function UsedByModal({ name, load, note, onClose }: UsedByModalProps) {
  const [uses, setUses] = useState<Uses | null>(null);
  const [error, setError] = useState('');

  useEffect(() => {
    let left = false;
    load().then((found) => { if (!left) setUses(found); }, (err) => { if (!left) setError((err as Error).message); });
    return () => { left = true; };
    // Only when it opens: `load` is a new function at each render of the page.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  return (
    <Modal open onClose={onClose} title={`Used by: ${name}`}>
      {error && <p role="alert" className="text-sm text-danger">{error}</p>}
      {!uses && !error && <Loader2 className="animate-spin text-accent-ink" size={24} aria-label="Loading" />}
      {uses && uses.agents.length + uses.steps.length === 0 && (
        <p className="text-sm text-ink-muted">No agent and no workflow uses it.</p>
      )}
      {uses && uses.agents.length + uses.steps.length > 0 && (
        <div className="space-y-4">
          <p className="text-sm text-ink-muted">{note}</p>
          {uses.agents.length > 0 && (
            <section>
              <h3 className="text-sm font-semibold text-ink">Agents ({uses.agents.length})</h3>
              <ul>{uses.agents.map((a) => <Use key={a.id} to={`/agents/${a.id}`} title={a.name} state={a.state} />)}</ul>
            </section>
          )}
          {uses.steps.length > 0 && (
            <section>
              <h3 className="text-sm font-semibold text-ink">Steps of workflows ({uses.steps.length})</h3>
              <ul>
                {uses.steps.map((s) => (
                  <Use key={s.id} to={`/workflows/${s.workflow_id}/nodes/${s.id}`} title={`${s.workflow_name}: ${s.name}`} state={s.state} />
                ))}
              </ul>
            </section>
          )}
        </div>
      )}
    </Modal>
  );
}
