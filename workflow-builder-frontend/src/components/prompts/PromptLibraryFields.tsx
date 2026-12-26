import { useRef, useState } from 'react';
import { BookOpen } from 'lucide-react';
import { useCanBuild } from '../../hooks/useRole';
import { useOnce } from '../../hooks/useOnce';
import { usePromptStore } from '../../stores/promptStore';
import { useUIStore } from '../../stores/uiStore';
import type { PromptConfig } from '../../types/node';
import type { PromptResponse } from '../../types/prompt';
import { linkState, linkTo, PROMPT_SECTIONS, promptTexts, textOf, unlinked, type LinkState } from '../../utils/promptLink';
import { askFirst } from '../shared/askFirst';
import Button from '../shared/Button';
import Modal from '../shared/Modal';

const SAID: Record<LinkState, string> = {
  current: 'It has the newest text.',
  behind: 'The library has a newer version. This agent keeps its text until you update it.',
  changed: 'You changed the text here. The library and everyone else keep theirs.',
  behind_and_changed: 'You changed the text here, and the library has a newer version.',
  differs: 'The text here is another one than in the library.',
};

interface PromptLibraryFieldsProps {
  config: Record<string, unknown>;
  onConfigChange: (config: Record<string, unknown>) => void;
}

/** The choice of a prompt of the library, and how the text of this agent compares with it. */
export default function PromptLibraryFields({ config, onConfigChange }: PromptLibraryFieldsProps) {
  const { prompts, loading, error, fetchPrompts, updatePrompt } = usePromptStore();
  const addToast = useUIStore((s) => s.addToast);
  const canBuild = useCanBuild();
  const { once, busy } = useOnce();
  const [comparing, setComparing] = useState(false);
  /** After waiting for the server: what was typed meanwhile stays. */
  const latest = useRef(config);
  latest.current = config;

  const promptId = config.prompt_id as string | undefined;
  const linked = prompts.find((p) => p.id === promptId);
  const state = linked && linkState(config, linked);

  const update = async (library: PromptResponse) => {
    if (state !== 'behind' && !await askFirst({
      title: 'Take the text of the library?',
      text: 'It replaces the text of this agent, with what was changed here.',
      action: 'Replace',
      danger: true,
    })) return;
    onConfigChange(linkTo(config, library));
    setComparing(false);
  };

  const publish = (library: PromptResponse) => once('publish', async () => {
    // Somebody may have changed it since this page was opened.
    await fetchPrompts();
    const now = usePromptStore.getState().prompts.find((p) => p.id === library.id) ?? library;
    const isNewer = linkState(config, now) !== 'changed';
    if (!await askFirst({
      title: `Save this text as the new version of '${library.name}'?`,
      text: `${isNewer ? 'It replaces the text that is in the library now, which stays in the version history. ' : ''}`
        + 'Agents that are linked to it keep their text until somebody updates them.',
      action: 'Save to library',
      danger: isNewer,
    })) return;
    const texts = promptTexts(config.prompt as Partial<PromptConfig> | undefined);
    try {
      // Nobody sees the examples in this form, so those of the library stay.
      await updatePrompt(library.id, { role: texts.role, task: texts.task, constraints: texts.constraints, structure: texts.structure });
      onConfigChange({ ...latest.current, prompt_base: texts });
      setComparing(false);
      addToast(`'${library.name}' has a new version in the library. Save this agent too.`, 'success');
    } catch (err) {
      addToast((err as Error).message, 'error');
    }
  });

  return (
    <>
      <div className="space-y-3">
        <div className="flex items-center gap-2">
          <BookOpen size={14} className="text-ink-muted" aria-hidden />
          <p className="text-sm text-ink-muted">Select from Prompt Library</p>
        </div>
        <select
          aria-label="Prompt of the library"
          value={linked?.id ?? ''}
          onChange={(e) => {
            const selected = prompts.find((p) => p.id === e.target.value);
            onConfigChange(selected ? linkTo(config, selected) : unlinked(config));
          }}
          className="w-full bg-surface border border-line-strong rounded-md px-3 py-2 text-sm text-ink focus:outline-none focus:border-focus"
        >
          <option value="">-- None (custom prompt) --</option>
          {prompts.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
        </select>
      </div>

      {promptId && !linked && !loading && !error && (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg bg-surface-sunken p-3">
          <p className="text-xs text-ink-muted">The library prompt that this text came from is no longer there. The text stays.</p>
          <Button size="sm" variant="secondary" onClick={() => onConfigChange(unlinked(config))}>Remove link</Button>
        </div>
      )}

      {linked && state && (
        <div
          className={`space-y-2 rounded-lg border p-3 ${state === 'current' || state === 'changed' ? 'border-accent/40 bg-accent-soft' : 'border-warning/40 bg-warning-soft'}`}
        >
          <p className="text-xs text-ink">
            Linked to library prompt: <strong>{linked.name}</strong>. <span role="status">{SAID[state]}</span>
          </p>
          {state !== 'current' && (
            <div className="flex flex-wrap gap-2">
              <Button size="sm" variant="secondary" onClick={() => setComparing(true)}>Compare</Button>
              <Button size="sm" variant={state === 'behind' ? 'primary' : 'secondary'} onClick={() => void update(linked)}>
                {state === 'behind' ? 'Update' : 'Use library text'}
              </Button>
              {canBuild && state !== 'behind' && (
                <Button size="sm" variant="secondary" disabled={busy.has('publish')} onClick={() => void publish(linked)}>Save to library</Button>
              )}
            </div>
          )}
        </div>
      )}

      {linked && (
        <Modal open={comparing} onClose={() => setComparing(false)} title={`This agent and '${linked.name}'`} size="wide">
          <div className="space-y-6">
            {PROMPT_SECTIONS.map(({ key, label }) => {
              const here = textOf(config.prompt as Partial<PromptConfig> | undefined, key);
              const there = textOf(linked, key);
              return here !== there && (
                <section key={key} aria-label={label}>
                  <h3 className="mb-2 text-sm font-semibold text-ink">{label}</h3>
                  <div className="grid gap-3 md:grid-cols-2">
                    {[{ title: 'This agent', text: here }, { title: 'Library', text: there }].map(({ title, text }) => (
                      <div key={title} className="min-w-0 rounded-lg bg-surface-sunken p-3">
                        <p className="mb-1 text-xs text-ink-muted">{title}</p>
                        <p className="whitespace-pre-wrap break-words text-sm text-ink">{text || '(empty)'}</p>
                      </div>
                    ))}
                  </div>
                </section>
              );
            })}
          </div>
        </Modal>
      )}
    </>
  );
}
