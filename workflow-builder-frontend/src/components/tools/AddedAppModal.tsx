import { useCallback, useEffect, useRef, useState } from 'react';
import { getAppOffer, type AppOffer, type ConnectedApp } from '../../api/connectedApps';
import Button from '../shared/Button';
import Modal from '../shared/Modal';
import SaveError from '../shared/SaveError';
import { askFirst } from '../shared/askFirst';
import ActionPicker from './ActionPicker';
import AppSearch from './AppSearch';
import AskedState from './AskedState';
import RightsField, { parseRights, rightsProblem } from './RightsField';
import { useAsked } from './useAsked';

const MOST_ACTIONS = 30;

interface PickedApp {
  toolkit: string;
  name: string;
}

interface AddedAppModalProps {
  /** An added app that is on, to change its actions. Without it an app is searched first. */
  app?: ConnectedApp;
  onClose: () => void;
  /** `scopes` only when they were changed. */
  onSave: (app: PickedApp, actions: string[], scopes?: string[]) => Promise<void>;
}

/** Adds an app from Composio's list, or changes what agents may do in one that was added. */
export default function AddedAppModal({ app, onClose, onSave }: AddedAppModalProps) {
  const [search, setSearch] = useState('');
  const [picked, setPicked] = useState<PickedApp | undefined>(app);
  const [changed, setChanged] = useState(false);
  const markChanged = useCallback(() => setChanged(true), []);

  const back = async () => {
    const leave = !changed || await askFirst({
      title: 'Go back without saving?',
      text: 'What you chose and typed for this app will be lost.',
      action: 'Go back without saving',
      cancel: 'Keep editing',
      danger: true,
    });
    if (!leave) return;
    setPicked(undefined);
    setChanged(false);
  };

  return (
    <Modal
      open size="wide" onClose={onClose} hasUnsavedInput={changed}
      title={app ? `Actions of ${app.name}` : picked ? `Add ${picked.name}` : 'Add app'}
    >
      {picked ? (
        <Choice
          app={picked} stored={app?.actions.map((a) => a.slug)}
          onBack={app ? undefined : () => void back()} onClose={onClose} onChanged={markChanged}
          onSave={(actions, scopes) => onSave(picked, actions, scopes)}
        />
      ) : (
        <AppSearch text={search} onText={setSearch} onPick={setPicked} />
      )}
    </Modal>
  );
}

interface ChoiceProps {
  app: PickedApp;
  /** The actions of an app that is on. */
  stored?: string[];
  onBack?: () => void;
  onClose: () => void;
  onChanged: () => void;
  onSave: (actions: string[], scopes?: string[]) => Promise<void>;
}

function Choice({ app, onBack, ...form }: ChoiceProps) {
  const { answer, error, loading, again } = useAsked((signal) => getAppOffer(app.toolkit, signal), app.toolkit);
  const top = useRef<HTMLDivElement>(null);
  // The button that led here is gone. The dialog has the name of the app now, and that is read out.
  useEffect(() => top.current?.closest<HTMLElement>('[role="dialog"]')?.focus(), []);

  return (
    <div ref={top} className="flex flex-col gap-4">
      {onBack && <Button type="button" size="sm" variant="ghost" className="-ml-2 self-start" onClick={onBack}>Back to the search</Button>}
      <AskedState
        loading={loading && `Reading the actions of ${app.name}. A big app takes a moment.`}
        done="The actions are here." error={error} onAgain={again}
      />
      {answer && <ChoiceForm offer={answer} {...form} />}
    </div>
  );
}

function ChoiceForm({ offer, stored, onClose, onChanged, onSave }: Omit<ChoiceProps, 'app' | 'onBack'> & { offer: AppOffer }) {
  const [chosen, setChosen] = useState<ReadonlySet<string>>(() => new Set(offer.actions.filter((a) => a.chosen).map((a) => a.slug)));
  const [rights, setRights] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [refused, setRefused] = useState('');
  const gone = stored?.filter((slug) => !offer.actions.some((a) => a.slug === slug)) ?? [];

  const toggle = useCallback((slug: string) => {
    onChanged();
    setChosen((all) => {
      const next = new Set(all);
      if (!next.delete(slug)) next.add(slug);
      return next;
    });
  }, [onChanged]);

  const save = async () => {
    setSaving(true);
    setRefused('');
    try {
      await onSave([...chosen], rights === null ? undefined : parseRights(rights));
    } catch (err) {
      setRefused((err as Error).message);
      setSaving(false);
    }
  };

  let problem = '';
  if (!chosen.size) problem = 'Choose at least one action.';
  else if (chosen.size > MOST_ACTIONS) problem = `Too many actions. Remove ${chosen.size - MOST_ACTIONS} to save.`;

  return (
    <>
      <p className="rounded-lg border border-warning/40 bg-warning-soft p-3 text-sm text-ink">
        Nobody of us has checked this app. Try it with a test account first.
      </p>
      <p className="text-sm text-ink-muted">
        Choose what agents may do. Each person connects an account of their own, and an agent uses only the account of whom
        it works for. What &quot;always asks first&quot; waits for a yes each time, and no builder can change that.
      </p>
      <p className="text-sm text-ink-muted">
        Each action makes every answer of an agent slower and more expensive. Choose only what you need.
      </p>
      {gone.length > 0 && (
        <p className="break-words text-sm text-warning">
          Composio no longer has these actions: {gone.join(', ')}. They are removed when you save.
        </p>
      )}
      <ActionPicker actions={offer.actions} chosen={chosen} most={MOST_ACTIONS} onToggle={toggle} />
      <RightsField
        saved={offer.scopes} typed={rights}
        onChange={(typed) => {
          onChanged();
          setRights(typed);
        }}
      />
      <SaveError text={refused} />
      <div className="flex flex-wrap items-center justify-end gap-2">
        <p role="status" className="mr-auto text-sm text-danger">{problem}</p>
        <Button type="button" variant="secondary" onClick={onClose}>Cancel</Button>
        <Button type="button" onClick={() => void save()} disabled={saving || Boolean(problem || rightsProblem(rights))}>
          {saving ? 'Saving...' : stored ? 'Save' : 'Turn on'}
        </Button>
      </div>
    </>
  );
}
