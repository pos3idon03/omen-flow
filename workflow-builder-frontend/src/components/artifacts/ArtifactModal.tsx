import { useId, useState, type FormEvent } from 'react';
import { Loader2, Plus, X } from 'lucide-react';
import { useTemplateStore } from '../../stores/templateStore';
import type { Artifact, ArtifactCategory, PaletteColor } from '../../types/template';
import {
  CATEGORIES, fileSize, isPicture, MAX_COLORS, MAX_PICTURE, NEW_COLOR, normalHex, paletteProblems,
} from '../../utils/artifacts';
import Button from '../shared/Button';
import Input from '../shared/Input';
import Modal from '../shared/Modal';
import SaveError from '../shared/SaveError';
import Select from '../shared/Select';
import TextArea from '../shared/TextArea';

const PICTURES = '.png,.jpg,.jpeg,.webp';
const FILES: Record<Exclude<ArtifactCategory, 'palette'>, string> = {
  image: PICTURES,
  logo: PICTURES,
  presentation: '.pptx,.ppt',
  newsletter: '.pdf,.docx,.doc',
  spreadsheet: '.xlsx,.xls,.csv',
  report: '.pdf,.docx,.doc',
  other: '.pptx,.ppt,.pdf,.docx,.doc,.xlsx,.xls,.csv',
};
type FileCategory = keyof typeof FILES;
const FILE_CATEGORIES = [{ value: '', label: 'Choose what the file is' }, ...CATEGORIES.filter(({ value }) => value !== 'palette').map(({ value, label }) => ({
  value, label: `${label} (${FILES[value as FileCategory].replace(/\./g, '').replace(/,/g, ', ')})`,
}))];
/** A logo that is uploaded as an image goes to the provider of a model, and is never put on a picture. */
const PICTURE_USES: Partial<Record<ArtifactCategory, string>> = {
  image: 'Image: the model goes by it.',
  logo: 'Logo: the app puts it on the finished image.',
};

/** What is made or changed: a new file, a new palette, or one that is there. */
export type Editing = 'file' | 'palette' | Artifact;

interface ArtifactModalProps {
  editing: Editing;
  onClose: () => void;
  onSaved: (artifact: Artifact) => void;
}

/** Uploads a file, or writes the name, the description and the colors. What was typed stays when it is refused. */
export default function ArtifactModal({ editing, onClose, onSaved }: ArtifactModalProps) {
  const id = useId();
  const { uploadTemplate, createPalette, updateTemplate } = useTemplateStore.getState();
  const saved = typeof editing === 'object' ? editing : null;
  const isPalette = editing === 'palette' || saved?.category === 'palette';
  const isUpload = editing === 'file';

  const [category, setCategory] = useState<FileCategory | ''>('');
  const [file, setFile] = useState<File | null>(null);
  const [name, setName] = useState(saved?.name ?? '');
  const [description, setDescription] = useState(saved?.description ?? '');
  const [tags, setTags] = useState(saved?.tags.join(', ') ?? '');
  const [colors, setColors] = useState<PaletteColor[]>(saved?.colors.length ? saved.colors : [NEW_COLOR]);
  /** The colors whose fields the person has left. All of them after a try to save. */
  const [checked, setChecked] = useState<ReadonlySet<number>>(new Set());
  const [hasAdded, setAdded] = useState(false);
  const [isTyped, setTyped] = useState(false);
  const [isSaving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState('');

  const problems = isPalette ? paletteProblems(colors) : [];
  const isTooBig = isUpload && !!file && !!category && isPicture(category) && file.size > MAX_PICTURE;
  const fileProblem = isTooBig
    ? `${category === 'logo' ? 'A logo' : 'An image'} may have up to 10 MB. This one has ${fileSize(file.size)}.` : '';
  const isReady = !!name.trim() && (!isUpload || (!!category && !!file && !fileProblem));

  const uses = category ? [PICTURE_USES[category]].filter(Boolean) : Object.values(PICTURE_USES);

  const chooseFile = (chosen: File | null) => {
    setFile(chosen);
    if (chosen && !name.trim()) setName(chosen.name.replace(/\.[^.]+$/, ''));
  };
  const changeColor = (index: number, to: Partial<PaletteColor>) =>
    setColors(colors.map((color, at) => (at === index ? { ...color, ...to } : color)));
  const fieldOf = (index: number, field: 'name' | 'hex') => `${id}-${index}-${field}`;
  const focusColor = (index: number, field: 'name' | 'hex') => document.getElementById(fieldOf(index, field))?.focus();

  const removeColor = (index: number) => {
    setAdded(false);
    setColors(colors.filter((_, at) => at !== index));
    setChecked(new Set([...checked].filter((at) => at !== index).map((at) => (at > index ? at - 1 : at))));
    focusColor(Math.max(0, index - 1), 'name');
  };

  const save = async () => {
    const about = { name: name.trim(), description: description.trim(), tags: tags.split(',').map((tag) => tag.trim()).filter(Boolean) };
    const own = colors.map((color) => ({ name: color.name.trim(), hex: normalHex(color.hex) }));
    if (isUpload) return uploadTemplate(file!, about.name, category, about.description, about.tags);
    if (!saved) return createPalette({ ...about, colors: own });
    return updateTemplate(saved.id, isPalette ? { ...about, colors: own } : about);
  };
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!isReady || isSaving) return;
    const wrong = problems.findIndex(Boolean);
    if (wrong >= 0) {
      setChecked(new Set(colors.keys()));
      focusColor(wrong, colors[wrong].name.trim() ? 'hex' : 'name');
      return;
    }
    setSaving(true);
    setSaveError('');
    try {
      onSaved(await save());
      onClose();
    } catch (err) {
      setSaveError((err as Error).message);
      setSaving(false);
    }
  };
  // What becomes of it is shown here.
  const close = () => {
    if (!isSaving) onClose();
  };

  let title = isUpload ? 'Upload an artifact' : 'New color palette';
  if (saved) title = `Edit '${saved.name}'`;

  return (
    <Modal open onClose={close} title={title} hasUnsavedInput={isTyped && !isSaving}>
      <form onSubmit={submit} onChange={() => setTyped(true)} className="space-y-4">
        {isUpload && (
          <>
            <div className="space-y-1.5">
              <Select
                id={`${id}-category`}
                label="Category"
                aria-describedby={`${id}-about-category`}
                value={category}
                onChange={(e) => setCategory(e.target.value as FileCategory | '')}
                options={FILE_CATEGORIES}
              />
              <div id={`${id}-about-category`} className="text-xs text-ink-subtle">
                {uses.map((use) => <p key={use}>{use} </p>)}
              </div>
            </div>
            <div className="flex flex-col gap-1.5">
              <label htmlFor={`${id}-file`} className="text-sm font-medium text-ink-muted">File</label>
              <input
                id={`${id}-file`}
                type="file"
                accept={category ? FILES[category] : undefined}
                aria-describedby={`${id}-about-file`}
                onChange={(e) => chooseFile(e.target.files?.[0] ?? null)}
                className="block w-full text-sm text-ink-muted file:mr-3 file:cursor-pointer file:rounded-md file:border-0 file:bg-accent-soft file:px-3 file:py-1.5 file:text-xs file:font-medium file:text-accent-ink"
              />
              <p id={`${id}-about-file`} className="text-xs text-ink-subtle">
                {category === 'logo' && 'Best is a PNG with a transparent background. A white logo cannot be seen on a light picture: '
                  + 'upload one with a colored background for those. '}
                Everyone who can sign in to the builder can see and use it.
              </p>
              <SaveError text={fileProblem} />
            </div>
          </>
        )}
        <Input id={`${id}-name`} label="Name" value={name} onChange={(e) => setName(e.target.value)} />
        <div className="space-y-1.5">
          <TextArea
            id={`${id}-description`}
            label="Description (optional)"
            aria-describedby={`${id}-about-description`}
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            rows={2}
          />
          <p id={`${id}-about-description`} className="text-xs text-ink-subtle">
            Agents and planners choose by this text. Say what it shows and when to use it.
          </p>
        </div>
        <Input id={`${id}-tags`} label="Tags (optional, comma-separated)" value={tags} onChange={(e) => setTags(e.target.value)} />

        {isPalette && (
          <fieldset>
            <legend className="text-sm font-medium text-ink-muted">Colors</legend>
            <ul className="mt-1.5 space-y-2">
              {colors.map((color, index) => {
                const problem = checked.has(index) ? problems[index] : '';
                const hex = normalHex(color.hex);
                const n = `Color ${index + 1}`;
                return (
                  <li key={index}>
                    <div className="flex items-center gap-2">
                      <input
                        type="color"
                        aria-label={`${n}: choose`}
                        value={/^#[0-9A-F]{6}$/.test(hex) ? hex.toLowerCase() : NEW_COLOR.hex}
                        onChange={(e) => changeColor(index, { hex: e.target.value.toUpperCase() })}
                        className="h-9 w-10 shrink-0 cursor-pointer rounded-md border border-line-strong bg-surface p-0.5"
                      />
                      <div className="min-w-0 flex-1">
                        <Input
                          id={fieldOf(index, 'name')}
                          aria-label={`${n}: name`}
                          placeholder="Name, for example Night blue"
                          autoFocus={hasAdded && index === colors.length - 1}
                          value={color.name}
                          onChange={(e) => changeColor(index, { name: e.target.value })}
                          aria-invalid={!!problem && !color.name.trim()}
                          aria-describedby={problem ? `${id}-${index}-problem` : undefined}
                        />
                      </div>
                      <div className="w-28 shrink-0">
                        <Input
                          id={fieldOf(index, 'hex')}
                          aria-label={`${n}: code`}
                          className="font-mono"
                          value={color.hex}
                          onChange={(e) => changeColor(index, { hex: e.target.value })}
                          onBlur={() => {
                            changeColor(index, { hex });
                            setChecked(new Set([...checked, index]));
                          }}
                          aria-invalid={!!problem && !!color.name.trim()}
                          aria-describedby={problem ? `${id}-${index}-problem` : undefined}
                        />
                      </div>
                      <Button
                        type="button"
                        variant="ghost"
                        size="sm"
                        aria-label={`Remove color ${index + 1}`}
                        disabled={colors.length === 1}
                        onClick={() => removeColor(index)}
                      >
                        <X size={14} aria-hidden />
                      </Button>
                    </div>
                    {problem && <p id={`${id}-${index}-problem`} className="mt-1 text-xs text-danger">{problem}</p>}
                  </li>
                );
              })}
            </ul>
            <Button
              type="button"
              size="sm"
              variant="secondary"
              className="mt-2"
              disabled={colors.length >= MAX_COLORS}
              onClick={() => {
                setAdded(true);
                setTyped(true);
                setColors([...colors, NEW_COLOR]);
              }}
            >
              <Plus size={14} aria-hidden /> Add color
            </Button>
          </fieldset>
        )}

        <SaveError text={saveError} />
        <div className="flex flex-wrap justify-end gap-2 border-t border-line pt-4">
          <Button type="button" variant="secondary" onClick={close} aria-disabled={isSaving}>Cancel</Button>
          <Button type="submit" disabled={!isReady} aria-disabled={isSaving}>
            {isSaving && <Loader2 size={14} aria-hidden className="animate-spin motion-reduce:animate-none" />}
            {isUpload ? (isSaving ? 'Uploading…' : 'Upload') : (isSaving ? 'Saving…' : 'Save')}
          </Button>
        </div>
      </form>
    </Modal>
  );
}
