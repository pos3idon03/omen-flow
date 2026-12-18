export interface PlanStep {
  title: string;
  status: 'pending' | 'active' | 'done' | 'failed';
}

/** The plan that an agent works on. */
export interface AgentPlan {
  /** Empty when the server does not name it. */
  agent: string;
  steps: PlanStep[];
}

const STATES: PlanStep['status'][] = ['pending', 'active', 'done', 'failed'];

/** The plans after a report of an agent, with its plan at the end. A report that cannot be read changes nothing. */
export function plansAfter(plans: AgentPlan[], reported: unknown, agent: string): AgentPlan[] {
  if (!Array.isArray(reported)) return plans;
  const steps = reported
    .filter((step) => step && typeof step.title === 'string' && step.title)
    .map(({ title, status }): PlanStep => ({ title, status: STATES.includes(status) ? status : 'pending' }));
  if (steps.length === 0 && reported.length > 0) return plans;
  const others = plans.filter((plan) => plan.agent !== agent);
  return steps.length > 0 ? [...others, { agent, steps }] : others;
}

export function formatElapsed(ms: number): string {
  const totalSec = Math.floor(ms / 1000);
  const min = Math.floor(totalSec / 60);
  const sec = totalSec % 60;
  return `${min}:${sec.toString().padStart(2, '0')}`;
}

const counted = (n: number, what: string) => `${n} ${what}${n === 1 ? '' : 's'}`;

/** One line about a run that has answered. None for a quick answer without a plan and without tools. */
export function runSummary(plans: AgentPlan[], tools: number, ms: number): string | undefined {
  const steps = plans.flatMap((plan) => plan.steps);
  if (steps.length === 0 && tools === 0) return undefined;
  const failed = steps.filter((step) => step.status === 'failed').length;
  // The answer is here, so the step that was at work is done, whether the server still says so or not.
  const done = steps.filter((step) => step.status === 'done' || step.status === 'active').length;
  return [
    steps.length > 0 && `${done < steps.length ? `${done} of ` : ''}${counted(steps.length, 'step')}`,
    failed > 0 && `${failed} failed`,
    tools > 0 && counted(tools, 'tool'),
    formatElapsed(ms),
  ].filter(Boolean).join(' · ');
}
