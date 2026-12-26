import { useEffect, useState } from 'react';
import { Loader2 } from 'lucide-react';
import { askForApproval, discardDraft, getDraft, publishDraft, sendDraftBack } from '../../api/agents';
import { useOnce } from '../../hooks/useOnce';
import { useUIStore } from '../../stores/uiStore';
import type { AgentDraft, StandaloneAgent } from '../../types/agent';
import { askFirst } from '../shared/askFirst';
import Button from '../shared/Button';
import DiffText from '../shared/DiffText';
import Modal from '../shared/Modal';
import TextArea from '../shared/TextArea';

interface DraftModalProps {
  agent: StandaloneAgent;
  onClose: () => void;
  /** `isDiscarded`: what the person sees of the draft is not saved anywhere any more. */
  onChanged: (agent: StandaloneAgent, isDiscarded: boolean) => void;
}

/** What a draft changes, and what the person may do with it. Whatever they do is about the draft that is shown. */
export default function DraftModal({ agent, onClose, onChanged }: DraftModalProps) {
  const addToast = useUIStore((s) => s.addToast);
  const { once, busy } = useOnce();
  const [draft, setDraft] = useState<AgentDraft | null>(null);
  const [error, setError] = useState('');
  const [note, setNote] = useState('');

  useEffect(() => {
    let left = false;
    getDraft(agent.id).then((found) => { if (!left) setDraft(found); }, (err) => { if (!left) setError((err as Error).message); });
    return () => { left = true; };
  }, [agent.id]);

  const act = (request: () => Promise<StandaloneAgent>, said: string, isDiscarded = false) => once('act', async () => {
    setError('');
    try {
      const updated = await request();
      addToast(said, 'success');
      onChanged(updated, isDiscarded);
      onClose();
    } catch (err) {
      setError((err as Error).message);
    }
  });

  const discard = async ({ revision }: AgentDraft) => {
    if (!await askFirst({
      title: 'Discard this draft?', text: 'Its changes are lost for everybody. The agent stays as it is.', action: 'Discard', danger: true,
    })) return;
    await act(() => discardDraft(agent.id, revision), 'Draft discarded', true);
  };

  const isWaiting = draft?.state === 'waiting';
  const mayDecide = isWaiting && !draft.not_publishable;
  const isBusy = busy.has('act');

  return (
    <Modal open onClose={onClose} title={`Draft of ${agent.name}`} size="large">
      {!draft && !error && <Loader2 className="animate-spin text-accent-ink" size={24} aria-label="Loading" />}
      {draft && (
        <div className="flex min-h-0 flex-1 flex-col gap-4">
          <p className="text-sm text-ink-muted">
            Changed by {draft.changed_by ?? 'somebody'}, {new Date(draft.changed_at).toLocaleString()}. Red is what runs use now, green is the draft.
          </p>
          {draft.note && (
            <p className="whitespace-pre-wrap rounded-lg bg-surface-sunken p-3 text-sm text-ink">
              <span className="font-semibold">{draft.note_by}: </span>{draft.note}
            </p>
          )}
          {draft.keys_changed && (
            <p className="rounded-lg bg-warning-soft p-3 text-sm text-warning">A key or an address was changed too. It is not shown here.</p>
          )}
          <div className="min-h-32 flex-1 overflow-y-auto rounded-lg border border-line bg-canvas py-2"><DiffText diff={draft.diff} /></div>

          {agent.needs_approval && !isWaiting && (
            <TextArea label="What changed, and why (optional)" rows={2} value={note} onChange={(e) => setNote(e.target.value)} />
          )}
          {mayDecide && agent.needs_approval && (
            <TextArea label="What should be changed first (only to send it back)" rows={2} value={note} onChange={(e) => setNote(e.target.value)} />
          )}
          {isWaiting && draft.not_publishable && <p role="status" className="text-sm text-ink-muted">{draft.not_publishable}</p>}
        </div>
      )}
      {error && <p role="alert" className="mt-3 text-sm text-danger">{error}</p>}
      {draft && (
        <div className="mt-4 flex shrink-0 flex-wrap justify-end gap-2">
          <Button variant="ghost" disabled={isBusy} onClick={() => void discard(draft)}>Discard draft</Button>
          {agent.needs_approval && !isWaiting && (
            <Button disabled={isBusy} onClick={() => void act(() => askForApproval(agent.id, note), 'Asked for approval')}>Ask for approval</Button>
          )}
          {agent.needs_approval && mayDecide && (
            <Button
              variant="secondary"
              disabled={isBusy || !note.trim()}
              onClick={() => void act(() => sendDraftBack(agent.id, draft.revision, note), 'Draft sent back')}
            >
              Send back
            </Button>
          )}
          {(!agent.needs_approval || mayDecide) && (
            <Button disabled={isBusy} onClick={() => void act(() => publishDraft(agent.id, draft.revision), 'Published')}>
              {agent.needs_approval ? 'Approve and publish' : 'Publish'}
            </Button>
          )}
        </div>
      )}
    </Modal>
  );
}
