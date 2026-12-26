import type { Uses } from '../types/uses';

const named = (kind: string, names: string[]) =>
  names.length > 0 && `by the ${kind}${names.length === 1 ? '' : 's'} ${names.map((name) => `'${name}'`).join(', ')}`;

/** For the question before something is deleted. `then` says what becomes of the users. */
export function usedBy({ agents, workflows }: { agents: string[]; workflows: string[] }, then: string): string {
  const users = [named('agent', agents), named('workflow', workflows)].filter(Boolean);
  return users.length > 0 ? `Used ${users.join(' and ')}. ${then}` : 'No agent and no workflow uses it.';
}

export const NOT_CHECKED = 'It could not be checked which agents and workflows use it.';

export const namesOf = ({ agents, steps }: Uses) => ({
  agents: agents.map(({ name }) => name),
  workflows: [...new Map(steps.map((step) => [step.workflow_id, step.workflow_name])).values()],
});
