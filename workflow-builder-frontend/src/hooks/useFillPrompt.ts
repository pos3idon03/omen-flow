import { useState } from 'react';
import { useTemplateStore } from '../stores/templateStore';
import { useToolStore } from '../stores/toolStore';
import { useUIStore } from '../stores/uiStore';
import type { PlannerRecommendedArtifact } from '../types/agent';
import type { PromptConfig } from '../types/node';
import type { ToolResponse } from '../types/tool';
import { AGENT_DEFAULT_PROMPT } from '../utils/nodeDefaults';
import type { PlannedPrompt } from '../utils/parsePlannedPrompt';

const EMPTY_PROMPT: PromptConfig = { role: '', task: '', constraints: '', structure: '', examples: '' };

/** Adds what the planner recommends to the chosen ids. The panel of the planner has asked for the stored artifacts. */
function addArtifacts(chosen: string[], recommended: PlannerRecommendedArtifact[]) {
  const { templates, loading, error } = useTemplateStore.getState();
  const isKnown = !loading && !error;
  const added: PlannerRecommendedArtifact[] = [];
  const notes: string[] = [];
  let logo = templates.find(({ id, category }) => category === 'logo' && chosen.includes(id))?.name;
  for (const one of recommended) {
    if ([...chosen, ...added.map(({ id }) => id)].includes(one.id)) continue;
    if (isKnown && !templates.some(({ id }) => id === one.id)) {
      notes.push(`No longer stored: ${one.name}.`);
    } else if (one.category === 'logo' && logo) {
      notes.push(`An agent has one logo: '${logo}' stays, '${one.name}' was not added.`);
    } else if (one.category === 'logo' && !isKnown && chosen.length > 0) {
      notes.push(`Could not check whether the agent has a logo, so '${one.name}' was not added.`);
    } else {
      if (one.category === 'logo') logo = one.name;
      added.push(one);
    }
  }
  return { added, notes };
}

/** "Use this prompt" of the planner, for the form of an agent. `saveLabel` is the button that saves this form. */
export function useFillPrompt(
  config: Record<string, unknown>,
  setConfig: (config: Record<string, unknown>) => void,
  saveLabel: string,
) {
  const addToast = useUIStore((s) => s.addToast);
  const tools = useToolStore((s) => s.tools);
  const [promptFilled, setPromptFilled] = useState(0);
  /** A prompt of the planner that would replace what the person wrote: it waits for their answer. */
  const [promptToConfirm, setPromptToConfirm] = useState<PlannedPrompt | null>(null);

  const fillPrompt = ({ fields, tools: names, artifacts = [] }: PlannedPrompt) => {
    const same = (a: string, b: string) => a.trim().toLowerCase() === b.trim().toLowerCase();
    const skills = (config.skills as string[]) || [];
    const added = new Set<ToolResponse>();
    const missing: string[] = [];
    const ambiguous: string[] = [];
    for (const name of new Set(names)) {
      // The planner reads both names of a tool and may use either.
      const named = tools.filter((t) => same(name, t.name));
      const matches = named.length > 0 ? named : tools.filter((t) => same(name, t.source_tool || ''));
      if (matches.length === 0) missing.push(name);
      else if (matches.length > 1) ambiguous.push(name);
      else if (!skills.includes(matches[0].id)) added.add(matches[0]);
    }
    const found = [...added];
    const templateIds = (config.template_ids as string[] | undefined) ?? [];
    const { added: newArtifacts, notes } = addArtifacts(templateIds, artifacts);

    setConfig({
      ...config,
      prompt: { ...EMPTY_PROMPT, ...(config.prompt as Partial<PromptConfig> | undefined), ...fields },
      // Still linked, saving would write this prompt over the one of the library.
      prompt_id: undefined,
      skills: [...skills, ...found.map((t) => t.id)],
      ...(newArtifacts.length > 0 && { template_ids: [...templateIds, ...newArtifacts.map(({ id }) => id)] }),
    });
    setPromptToConfirm(null);
    setPromptFilled((n) => n + 1);
    addToast([
      'The prompt is in the Prompt tab. It is not saved yet.',
      found.length > 0 && `Tools added: ${found.map((t) => t.name).join(', ')}.`,
      newArtifacts.length > 0 && `Artifacts added: ${newArtifacts.map(({ name }) => name).join(', ')}.`,
      ...notes,
      missing.length > 0 && `Not found: ${missing.join(', ')}. Add what you need in the Skills tab.`,
      ambiguous.length > 0 && `More than one tool is called: ${ambiguous.join(', ')}. Choose in the Skills tab.`,
      config.prompt_id && 'The prompt of the library stays as it was and is not linked any more.',
      `Press ${saveLabel} to save it.`,
    ].filter(Boolean).join(' '), missing.length + ambiguous.length + notes.length > 0 ? 'info' : 'success');
  };

  const handleUsePrompt = (planned: PlannedPrompt) => {
    const now = config.prompt as Partial<PromptConfig> | undefined;
    const replacesOwnText = (Object.keys(planned.fields) as (keyof PlannedPrompt['fields'])[]).some((key) => {
      const text = now?.[key]?.trim();
      return text && text !== AGENT_DEFAULT_PROMPT[key].trim() && text !== planned.fields[key];
    });
    if (replacesOwnText) setPromptToConfirm(planned);
    else fillPrompt(planned);
  };

  return {
    promptFilled,
    handleUsePrompt,
    /** The props of ReplacePromptModal. */
    replaceQuestion: {
      open: !!promptToConfirm,
      onCancel: () => setPromptToConfirm(null),
      onReplace: () => promptToConfirm && fillPrompt(promptToConfirm),
    },
  };
}
