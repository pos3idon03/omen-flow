import { useEffect, useState } from 'react';
import Modal from '../shared/Modal';
import Button from '../shared/Button';
import Input from '../shared/Input';
import TextArea from '../shared/TextArea';
import * as skillApi from '../../api/skills';
import { useToolStore } from '../../stores/toolStore';
import type { SkillResponse } from '../../types/skill';

type Way = 'upload' | 'github' | 'draft' | 'editor';

const WAYS: { key: Way; label: string }[] = [
  { key: 'upload', label: 'Upload a file' },
  { key: 'github', label: 'From GitHub' },
  { key: 'draft', label: 'Draft with AI' },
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
  const [request, setRequest] = useState('');
  const [toolIds, setToolIds] = useState<string[]>([]);
  /** The editor holds a draft of the model, which the builder has not saved yet. */
  const [isDraft, setIsDraft] = useState(false);
  const tools = useToolStore((s) => s.tools);
  const fetchTools = useToolStore((s) => s.fetchTools);

  useEffect(() => {
    if (way === 'draft') fetchTools();
  }, [way, fetchTools]);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');

  const ready = way === 'upload' ? !!file
    : way === 'github' ? !!url.trim()
    : way === 'draft' ? !!request.trim()
    : !!name.trim() && !!description.trim();

  const close = () => {
    setWay('upload');
    setFile(null);
    setUrl('');
    setName('');
    setDescription('');
    setBody('');
    setRequest('');
    setToolIds([]);
    setIsDraft(false);
    setError('');
    onClose();
  };

  /** The draft goes to the editor: nothing is saved before the builder has read it. */
  const draft = async () => {
    setSaving(true);
    setError('');
    try {
      const d = await skillApi.draftSkill(request.trim(), toolIds);
      setName(d.name);
      setDescription(d.description);
      setBody(d.body);
      setIsDraft(true);
      setWay('editor');
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setSaving(false);
    }
  };

  const add = async () => {
    if (way === 'draft') return draft();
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
      hasUnsavedInput={!!file || !!url || !!name || !!description || !!body || !!request}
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

        {way === 'draft' && (
          <div className="space-y-4">
            <div className="space-y-1.5">
              <TextArea
                id="skill-request"
                label="What should the skill do?"
                rows={4}
                maxLength={4000}
                placeholder="Write the weekly sales report from the spreadsheet, with a chart and three key points."
                value={request}
                onChange={(e) => setRequest(e.target.value)}
              />
              <p className="text-xs text-spotify-lightgray">The system model writes a first version. You review it before it is saved.</p>
            </div>
            {tools.length > 0 && (
              <fieldset className="space-y-1.5">
                <legend className="text-sm text-spotify-silver font-medium">Tools the agent will have (optional)</legend>
                <div className="flex flex-wrap gap-x-4 gap-y-1 max-h-40 overflow-y-auto">
                  {tools.map((t) => (
                    <label key={t.id} className="flex items-center gap-2 text-sm text-spotify-silver cursor-pointer">
                      <input
                        type="checkbox"
                        className="accent-spotify-green"
                        checked={toolIds.includes(t.id)}
                        disabled={!toolIds.includes(t.id) && toolIds.length >= 20}
                        onChange={() => setToolIds((ids) => ids.includes(t.id) ? ids.filter((i) => i !== t.id) : [...ids, t.id])}
                      />
                      {t.name}
                    </label>
                  ))}
                </div>
              </fieldset>
            )}
          </div>
        )}

        {way === 'editor' && (
          <div className="space-y-4">
            {isDraft && (
              <p className="text-xs text-spotify-green">A draft of the model. Read it and change what is wrong, then save.</p>
            )}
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
            {saving ? (way === 'draft' ? 'Drafting...' : 'Adding...')
              : way === 'upload' ? 'Upload' : way === 'github' ? 'Import' : way === 'draft' ? 'Draft' : 'Save'}
          </Button>
        </div>
      </div>
    </Modal>
  );
}
