import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import type { DeepAgentPlan } from '../api/deepAgent';
import PlanCard from '../components/deepAgent/PlanCard';
import { useDeepAgentStore } from '../stores/deepAgentStore';

const STEP = { step_number: 1, agent_id: 'a1', agent_name: 'Writer', description: 'Write it', expected_input: '' };
const planWith = (step: Record<string, unknown>) => ({ reasoning: 'r', steps: [{ ...STEP, ...step }] }) as DeepAgentPlan;

beforeEach(() => {
  Element.prototype.scrollIntoView = vi.fn();
  useDeepAgentStore.setState(useDeepAgentStore.getInitialState(), true);
});

describe('the skills a plan gives a step', () => {
  it('are named under its tools', () => {
    render(<PlanCard plan={planWith({
      tools: [{ id: 't1', name: 'PowerPoint' }],
      skills: [{ id: 'k1', name: 'pitch-deck' }, { id: 'k2' }],
    })} isNewest />);
    expect(screen.getByText('Extra skills:').parentElement).toHaveTextContent('Extra skills: pitch-deck, k2');
    expect(screen.getByText('Extra tools:')).toBeInTheDocument();
  });

  it.each([
    ['has none', []],
    ['is of an older plan', undefined],
    ['has null', null],
    ['has no list', { id: 'k1' }],
  ])('are not mentioned when the step %s', (_what, skills) => {
    render(<PlanCard plan={planWith({ skills })} isNewest />);
    expect(screen.getByText('Write it')).toBeInTheDocument();
    expect(screen.queryByText(/Extra skills/)).not.toBeInTheDocument();
  });
});
