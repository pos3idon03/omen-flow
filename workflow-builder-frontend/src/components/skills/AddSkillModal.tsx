import { useState } from 'react';
import Modal from '../shared/Modal';
import Button from '../shared/Button';
import Input from '../shared/Input';
import TextArea from '../shared/TextArea';
import * as skillApi from '../../api/skills';
import type { SkillResponse } from '../../types/skill';

type Way = 'upload' | 'github' | 'editor';

const WAYS: { key: Way; label: string }[] = [
  { key: 'upload', label: 'Upload a file' },
  { key: 'github', label: 'From GitHub' },
  { key: 'editor', label: 'Write it' },
];

export const NAME_RULE = 'Lowercase letters, digits and single hyphens, such as web-research.';
export const DESCRIPTION_RULE = 'What the skill does and when to use it. Agents and the planner choose skills by this.';

interface AddSkillModalProps {
  open: boolean;
  onClose: () => void;
  onAdded: (skill: SkillResponse) => void;
}

/** Adds a skill in one of three ways. A refusal of the server stays on the form, so it can be put right. */
export default function AddSkillModal({ open, onClose, onAdded }: AddSkillModalProps) {
  const [way, setWay] = useState<Way>('upload');
  const [file, setFile] = useState<File | null>(null);
  const [url, setUrl] = useState('');
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [body, setBody] = useState('');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');

  const ready = way === 'upload' ? !!file
    : way === 'github' ? !!url.trim()
    : !!name.trim() && !!description.trim();

  const close = () => {
    setWay('upload');
    setFile(null);
    setUrl('');
    setName('');
    setDescription('');
    setBody('');
    setError('');
    onClose();
  };

  const add = async () => {
    setSaving(true);
    setError('');
    try {
      const skill = way === 'upload' ? await skillApi.uploadSkill(file!)
        : way === 'github' ? await skillApi.importSkill(url.trim())
        : await skillApi.createSkill({ name: name.trim(), description: description.trim(), body });
      onAdded(skill);
      close();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setSaving(false);
    }
  };

  return (
    <Modal
      open={open}
      onClose={close}
      title="Add a skill"
      size="wide"
      hasUnsavedInput={!!file || !!url || !!name || !!description || !!body}
    >
      <div className="space-y-4">
        <div className="flex gap-2" role="group" aria-label="How to add it">
          {WAYS.map((w) => (
            <Button
              key={w.key}
              size="sm"
              variant={way === w.key ? 'primary' : 'secondary'}
              aria-pressed={way === w.key}
              onClick={() => { setWay(w.key); setError(''); }}
            >
              {w.label}
            </Button>
          ))}
        </div>

        {way === 'upload' && (
          <div className="flex flex-col gap-1.5">
            <label htmlFor="skill-file" className="text-sm text-spotify-silver font-medium">Skill file</label>
            <input
              id="skill-file"
              type="file"
              accept=".zip,.skill,.md"
              onChange={(e) => setFile(e.target.files?.[0] ?? null)}
              className="text-sm text-spotify-silver"
            />
            <p className="text-xs text-spotify-lightgray">
              A .zip or .skill holding a folder with a SKILL.md, or a SKILL.md alone. Up to 5 MB.
            </p>
          </div>
        )}

        {way === 'github' && (
          <div className="space-y-1.5">
            <Input
              id="skill-url"
              label="Folder link"
              placeholder="https://github.com/owner/repo/tree/main/skills/name"
              value={url}
              onChange={(e) => setUrl(e.target.value)}
            />
            <p className="text-xs text-spotify-lightgray">The folder that holds the SKILL.md, in a public repository.</p>
          </div>
        )}

        {way === 'editor' && (
          <div className="space-y-4">
            <div className="space-y-1.5">
              <Input id="skill-name" label="Name" placeholder="web-research" value={name} onChange={(e) => setName(e.target.value)} />
              <p className="text-xs text-spotify-lightgray">{NAME_RULE}</p>
            </div>
            <div className="space-y-1.5">
              <TextArea id="skill-description" label="Description" rows={3} value={description} onChange={(e) => setDescription(e.target.value)} />
              <p className="text-xs text-spotify-lightgray">{DESCRIPTION_RULE}</p>
            </div>
            <TextArea id="skill-body" label="Instructions" rows={10} placeholder="# Steps" value={body} onChange={(e) => setBody(e.target.value)} />
          </div>
        )}

        {error && <p role="alert" className="text-sm text-spotify-red">{error}</p>}

        <div className="flex justify-end gap-3 pt-2">
          <Button variant="secondary" onClick={close}>Cancel</Button>
          <Button onClick={add} disabled={!ready || saving}>
            {saving ? 'Adding...' : way === 'upload' ? 'Upload' : way === 'github' ? 'Import' : 'Save'}
          </Button>
        </div>
      </div>
    </Modal>
  );
}
