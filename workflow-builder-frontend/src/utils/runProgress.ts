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
