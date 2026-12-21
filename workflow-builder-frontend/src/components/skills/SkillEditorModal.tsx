import { useEffect, useState } from 'react';
import { Loader2 } from 'lucide-react';
import Modal from '../shared/Modal';
import Button from '../shared/Button';
import Input from '../shared/Input';
import TextArea from '../shared/TextArea';
import * as skillApi from '../../api/skills';
import type { SkillResponse, UpdateSkillRequest } from '../../types/skill';
import { DESCRIPTION_RULE, NAME_RULE } from './AddSkillModal';

interface SkillEditorModalProps {
  /** The skill to open, or null when closed. */
  skillId: string | null;
  /** Shows the skill without letting it be changed. */
  readOnly: boolean;
  onClose: () => void;
  onSaved: (skill: SkillResponse) => void;
}

/** Opens a whole skill. Its other files are shown as they are: they are changed by uploading the skill again. */
export default function SkillEditorModal({ skillId, readOnly, onClose, onSaved }: SkillEditorModalProps) {
  const [skill, setSkill] = useState<SkillResponse | null>(null);
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [body, setBody] = useState('');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    setSkill(null);
    setError('');
    if (!skillId) return;
    let current = true;
    skillApi.getSkill(skillId).then(
      (s) => {
        if (!current) return;
        setSkill(s);
        setName(s.name);
        setDescription(s.description);
        setBody(s.body);
      },
      (err) => current && setError((err as Error).message),
    );
    return () => { current = false; };
  }, [skillId]);

  const changes: UpdateSkillRequest = skill ? {
    ...(name.trim() !== skill.name ? { name: name.trim() } : {}),
    ...(description.trim() !== skill.description ? { description: description.trim() } : {}),
    ...(body !== skill.body ? { body } : {}),
  } : {};
  const changed = Object.keys(changes).length > 0;

  const save = async () => {
    if (!skill) return;
    setSaving(true);
    setError('');
    try {
      onSaved(await skillApi.updateSkill(skill.id, changes));
      onClose();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setSaving(false);
    }
  };

  const files = Object.entries(skill?.files ?? {});

  return (
    <Modal
      open={!!skillId}
      onClose={onClose}
      title={readOnly ? 'Skill' : 'Edit skill'}
      size="wide"
      hasUnsavedInput={changed}
    >
      {!skill && !error && (
        <div className="flex justify-center py-10"><Loader2 className="animate-spin text-spotify-green" size={24} /></div>
      )}
      {skill && (
        <div className="space-y-4">
          <div className="space-y-1.5">
            <Input id="skill-name" label="Name" value={name} readOnly={readOnly} onChange={(e) => setName(e.target.value)} />
            {!readOnly && <p className="text-xs text-spotify-lightgray">{NAME_RULE}</p>}
          </div>
          <div className="space-y-1.5">
            <TextArea id="skill-description" label="Description" rows={3} value={description} readOnly={readOnly} onChange={(e) => setDescription(e.target.value)} />
            {!readOnly && <p className="text-xs text-spotify-lightgray">{DESCRIPTION_RULE}</p>}
          </div>
          <TextArea id="skill-body" label="Instructions" rows={12} value={body} readOnly={readOnly} onChange={(e) => setBody(e.target.value)} />
          {files.length > 0 && (
            <div className="space-y-1.5">
              <p className="text-sm text-spotify-silver font-medium">Other files</p>
              {files.map(([path, text]) => (
                <details key={path} className="rounded border border-spotify-gray/40 px-3 py-2">
                  <summary className="cursor-pointer text-sm text-spotify-white font-mono">{path}</summary>
                  <pre className="mt-2 max-h-64 overflow-auto whitespace-pre-wrap text-xs text-spotify-silver">{text}</pre>
                </details>
              ))}
              {!readOnly && (
                <p className="text-xs text-spotify-lightgray">To change these files, upload the skill again.</p>
              )}
            </div>
          )}
        </div>
      )}
      {error && <p role="alert" className="mt-4 text-sm text-spotify-red">{error}</p>}
      <div className="flex justify-end gap-3 pt-4">
        <Button variant="secondary" onClick={onClose}>{readOnly ? 'Close' : 'Cancel'}</Button>
        {!readOnly && (
          <Button onClick={save} disabled={!skill || !changed || !name.trim() || !description.trim() || saving}>
            {saving ? 'Saving...' : 'Save'}
          </Button>
        )}
      </div>
    </Modal>
  );
}
