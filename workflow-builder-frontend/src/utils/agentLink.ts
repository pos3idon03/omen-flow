import type { AgentLink, PromptConfig } from '../types/node';

type Config = Record<string, unknown>;

/** What the server puts before the instructions of a step, at the end of the task of its agent. */
const HEADING = '\n\n## Only for this step\n';
const OF_THE_STEP = ['agent_link', 'step_instructions', 'position'];

export const linkOf = (config: Config | undefined): AgentLink | undefined => config?.agent_link as AgentLink | undefined;

export const instructionsOf = (config: Config) => (config.step_instructions as string | undefined) ?? '';

/** The step with this agent, before it is saved: the server adds the rest. */
export const linkedTo = (config: Config, agent_id: string, version: string | null): Config => ({
  ...Object.fromEntries(OF_THE_STEP.filter((key) => key in config).map((key) => [key, config[key]])),
  agent_link: { agent_id, version },
});

/** Whether the config of the agent is in it, as it is after a save. */
export const isWhole = (config: Config) => Object.keys(config).some((key) => !OF_THE_STEP.includes(key));

/** The step as a copy that does the same, with its instructions in its own task. */
export function asCopy(config: Config): Config {
  const { agent_link: _link, step_instructions: _text, ...own } = config;
  const prompt = own.prompt as Partial<PromptConfig> | undefined;
  const task = prompt?.task ?? '';
  const end = task.lastIndexOf(HEADING);
  const text = instructionsOf(config).trim();
  if (end < 0 && !text) return own;
  return { ...own, prompt: { ...prompt, task: (end < 0 ? task : task.slice(0, end)) + (text && HEADING + text) } };
}
