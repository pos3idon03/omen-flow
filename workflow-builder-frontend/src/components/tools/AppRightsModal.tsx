import { useState } from 'react';
import { getAppScopes, type ConnectedApp } from '../../api/connectedApps';
import Button from '../shared/Button';
import Modal from '../shared/Modal';
import SaveError from '../shared/SaveError';
import AskedState from './AskedState';
import RightsField, { parseRights, rightsProblem } from './RightsField';
import { useAsked } from './useAsked';

interface AppRightsModalProps {
  app: ConnectedApp;
  onClose: () => void;
  onSave: (scopes: string[]) => Promise<void>;
}

/** The rights that the sign-in of an app asks people for. */
export default function AppRightsModal({ app, onClose, onSave }: AppRightsModalProps) {
  const { answer, error, loading, again } = useAsked((signal) => getAppScopes(app.toolkit, signal), app.toolkit);
  const [typed, setTyped] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [refused, setRefused] = useState('');

  const save = async () => {
    if (typed === null) return;
    setSaving(true);
    setRefused('');
    try {
      await onSave(parseRights(typed));
    } catch (err) {
      setRefused((err as Error).message);
      setSaving(false);
    }
  };

  return (
    <Modal open onClose={onClose} title={`Rights of ${app.name}`} hasUnsavedInput={typed !== null}>
      <div className="flex flex-col gap-4">
        <AskedState
          loading={loading && 'Reading the rights...'} done="The rights are here."
          error={error} onAgain={again}
        />
        {answer && <RightsField saved={answer} typed={typed} onChange={setTyped} />}
        <SaveError text={refused} />
        <div className="flex flex-wrap justify-end gap-2">
          <Button type="button" variant="secondary" onClick={onClose}>Cancel</Button>
          <Button type="button" onClick={() => void save()} disabled={saving || typed === null || Boolean(rightsProblem(typed))}>
            {saving ? 'Saving...' : 'Save'}
          </Button>
        </div>
      </div>
    </Modal>
  );
}
