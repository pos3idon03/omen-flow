import { useEffect, useRef, useState, type FormEvent } from 'react';
import { Link } from 'react-router-dom';
import { CheckCircle2, CopyPlus, Loader2 } from 'lucide-react';
import { copyWithChanges } from '../../api/workflowPlanner';
import type { ChangedCopy as Made, Changes } from '../../types/workflowPlanner';
import { isLost } from '../../utils/failedRequest';
import { recall, remember } from '../../utils/tabMemory';
import { VisibleText } from '../shared/ActionArguments';
import Button from '../shared/Button';
import Input from '../shared/Input';
import Modal from '../shared/Modal';
import SaveError from '../shared/SaveError';

const CHANGED = 'The workflow has changed since this list was made, so no copy was created. Ask for a new list first.';
const NO_ANSWER = 'No answer came. It may be there all the same: look under Workflows before you try again.';

interface ChangedCopyProps {
  changes: Changes;
  workflowName: string;
  conversationId: string;
  messageId: string;
  onAskAgain: () => void;
  /** The planner is at work. */
  isBusy: boolean;
}

/** Makes a new workflow with all changes of a list, after the person has approved them. */
export default function ChangedCopy({ changes, workflowName, conversationId, messageId, onAskAgain, isBusy }: ChangedCopyProps) {
  const key = `changed-copies:${conversationId}`;
  const [made, setMade] = useState(() => recall<Record<string, Made>>(key)[messageId]);
  const [isOpen, setOpen] = useState(false);
  const [isNew, setNew] = useState(false);
  const outcome = useRef<HTMLParagraphElement>(null);
  // After the dialog has given the focus back to a button that is gone.
  useEffect(() => {
    if (isNew) outcome.current?.focus();
  }, [isNew, made]);

  const hasNewStep = changes.items.some(({ action }) => action === 'add_step');
  return (
    <div className="rounded-md border border-line bg-surface p-3 text-sm">
      {made ? (
        <>
          <p ref={outcome} tabIndex={-1} className="flex items-start gap-1.5 break-words text-ink">
            <CheckCircle2 size={16} aria-hidden className="mt-0.5 shrink-0 text-success" />
            <span className="min-w-0">You have created the copy '<VisibleText text={made.name} />' from this list.</span>
          </p>
          {made.notes.length > 0 && (
            <>
              <p className="mt-2 font-medium text-ink">What you do there</p>
              <ul className="mt-1 list-disc space-y-1 pl-4 text-ink-muted marker:text-ink-subtle">
                {made.notes.map((note, index) => <li key={index} className="break-words">{note}</li>)}
              </ul>
            </>
          )}
          <div className="mt-2 flex flex-wrap items-center gap-2">
            <Link to={`/workflows/${made.workflow_id}`} className="btn btn-primary btn-sm">Open the copy</Link>
            <Button size="sm" variant="ghost" onClick={() => setOpen(true)}>Create another copy</Button>
          </div>
        </>
      ) : (
        <>
          <p className="text-ink-muted">
            {hasNewStep ? 'Easier, because steps are added: make' : 'Or make'} a new workflow with all these changes. This one stays as it is.
          </p>
          <Button size="sm" variant="secondary" className="mt-2" onClick={() => setOpen(true)}>
            <CopyPlus size={14} aria-hidden /> Create a changed copy
          </Button>
        </>
      )}
      {isOpen && (
        <CopyDialog
          claims={changes.claims.map(({ text }) => text)}
          firstName={`${workflowName} (changed)`}
          create={(name) => copyWithChanges(conversationId, messageId, name)}
          onCreated={(copy) => {
            remember<Record<string, Made>>(key, { [messageId]: copy });
            setMade(copy);
            setNew(true);
            setOpen(false);
          }}
          onClose={() => setOpen(false)}
          onAskAgain={() => {
            setOpen(false);
            onAskAgain();
          }}
          isBusy={isBusy}
        />
      )}
    </div>
  );
}

interface CopyDialogProps {
  claims: string[];
  firstName: string;
  create: (name: string) => Promise<Made>;
  onCreated: (copy: Made) => void;
  onClose: () => void;
  onAskAgain: () => void;
  isBusy: boolean;
}

function CopyDialog({ claims, firstName, create, onCreated, onClose, onAskAgain, isBusy }: CopyDialogProps) {
  const [name, setName] = useState(firstName);
  const [confirmed, setConfirmed] = useState<ReadonlySet<number>>(new Set());
  const [isCreating, setCreating] = useState(false);
  const [failure, setFailure] = useState<{ text: string; isOutdated?: boolean } | null>(null);
  const isAsked = useRef(false);
  const isReady = !!name.trim() && confirmed.size === claims.length;

  const toggle = (index: number) => {
    const next = new Set(confirmed);
    if (!next.delete(index)) next.add(index);
    setConfirmed(next);
  };

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    // Not twice by a double click, which comes before the page is drawn again.
    if (!isReady || isAsked.current) return;
    isAsked.current = true;
    setCreating(true);
    setFailure(null);
    try {
      onCreated(await create(name.trim()));
    } catch (err) {
      const isOutdated = (err as { code?: string }).code === 'workflow_changed';
      if (isOutdated) setFailure({ text: CHANGED, isOutdated });
      else setFailure({ text: isLost(err) ? NO_ANSWER : (err as Error).message || 'The copy could not be created.' });
      setCreating(false);
      isAsked.current = false;
    }
  };
  // What becomes of the request is shown here.
  const close = () => {
    if (!isCreating) onClose();
  };

  return (
    <Modal open onClose={close} title="Create a changed copy" hasUnsavedInput={!isCreating && (name !== firstName || confirmed.size > 0)}>
      <form onSubmit={submit} className="space-y-4 text-sm text-ink">
        <p>This makes a new workflow with all changes of the list. The original stays as it is.</p>
        <Input id="copy-name" label="Name" value={name} onChange={(e) => setName(e.target.value)} />
        {claims.length > 0 && (
          <fieldset>
            <legend className="font-semibold">Please confirm</legend>
            <p className="mt-1 text-ink-muted">Tick each one if you want it so. If not, close this and ask for a change.</p>
            {claims.map((text, index) => (
              <label key={index} className="flex cursor-pointer items-start gap-2 py-1.5">
                <input
                  type="checkbox"
                  checked={confirmed.has(index)}
                  onChange={() => toggle(index)}
                  className="mt-0.5 h-4 w-4 shrink-0 accent-accent"
                />
                <span className="min-w-0 break-words"><VisibleText text={text} /></span>
              </label>
            ))}
          </fieldset>
        )}
        <p>The texts and the code in the list are part of what you approve. Read them before you create the copy.</p>
        <p className="text-ink-muted">Not copied: connections to Telegram and Slack, schedules, and which job positions have access.</p>
        <SaveError text={failure?.text} />
        <div className="flex flex-wrap justify-end gap-2 border-t border-line pt-4">
          <Button type="button" variant="secondary" onClick={close} aria-disabled={isCreating}>Cancel</Button>
          {failure?.isOutdated ? (
            <Button type="button" onClick={onAskAgain} disabled={isBusy}>Ask for a new list</Button>
          ) : (
            // Not `disabled` while it is created: it would lose the focus.
            <Button type="submit" disabled={!isReady} aria-disabled={isCreating}>
              {isCreating && <Loader2 size={14} aria-hidden className="animate-spin motion-reduce:animate-none" />}
              {isCreating ? 'Creating…' : 'Create copy'}
            </Button>
          )}
        </div>
      </form>
    </Modal>
  );
}
