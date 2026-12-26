import type { PromptConfig } from '../types/node';
import type { PromptResponse } from '../types/prompt';

/**
 * How the prompt of an agent compares with the one of the library that it is linked to. The server has the same rules
 * in `features/prompts/library_link.py`.
 */
export type LinkState = 'current' | 'behind' | 'changed' | 'behind_and_changed' | 'differs';

/** What an agent reads of its prompt. The examples are kept, but no agent is told them. */
export const PROMPT_SECTIONS = [
  { key: 'role', label: 'Role' },
  { key: 'task', label: 'Execution Protocol (SOP)' },
  { key: 'constraints', label: 'Constraints' },
  { key: 'structure', label: 'Output Structure' },
] as const;

type Texts = Partial<Record<keyof PromptConfig, string | null>>;

export const textOf = (prompt: Texts | undefined, key: keyof PromptConfig) => (prompt?.[key] ?? '').trim();

const isSame = (a: Texts | undefined, b: Texts | undefined) =>
  PROMPT_SECTIONS.every(({ key }) => textOf(a, key) === textOf(b, key));

export function linkState(config: Record<string, unknown>, library: Texts): LinkState {
  const text = config.prompt as Texts | undefined;
  const base = config.prompt_base as Texts | undefined;
  if (isSame(text, library)) return 'current';
  if (!base) return 'differs';
  if (isSame(base, library)) return 'changed';
  return isSame(base, text) ? 'behind' : 'behind_and_changed';
}

export const promptTexts = (prompt: Texts | undefined): PromptConfig => ({
  role: prompt?.role ?? '',
  task: prompt?.task ?? '',
  constraints: prompt?.constraints ?? '',
  structure: prompt?.structure ?? '',
  examples: prompt?.examples ?? '',
});

/** Takes the text of the library, and keeps next to it which one it was. The agent runs on `prompt`. */
export const linkTo = (config: Record<string, unknown>, library: PromptResponse): Record<string, unknown> => ({
  ...config,
  prompt: promptTexts(library),
  prompt_id: library.id,
  prompt_base: promptTexts(library),
});

/** The text stays, and has nothing to do with the library any more. */
export const unlinked = (config: Record<string, unknown>): Record<string, unknown> => ({
  ...config,
  prompt_id: undefined,
  prompt_base: undefined,
});
