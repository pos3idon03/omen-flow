import { describe, it, expect } from 'vitest';
import { cleanup, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { useState } from 'react';
import RuleRouterFields from '../components/editor/RuleRouterFields';
import type { NodeResponse, RouterConfig } from '../types/node';

const node = (id: string, name: string, node_type: string) => ({ id, name, node_type } as unknown as NodeResponse);
const STEPS = [node('p', 'Pay', 'agent'), node('a', 'Ask Finance', 'human'), node('e', 'End', 'end')];

function show(start: RouterConfig = { router_type: 'rule', conditions: [] }) {
  let last = start;
  function Holder() {
    const [config, setConfig] = useState(start);
    last = config;
    return (
      <RuleRouterFields
        config={config} updateConfig={(key, value) => setConfig({ ...config, [key]: value })}
        steps={STEPS} connectedIds={['p', 'e']}
      />
    );
  }
  render(<Holder />);
  return { saved: () => last, user: userEvent.setup() };
}

describe('RuleRouterFields', () => {
  it('writes a rule and the step for all other cases', async () => {
    const { saved, user } = show();
    await user.click(screen.getByRole('button', { name: 'Add rule' }));
    await user.type(screen.getByLabelText('Rule 1: field'), 'status');
    await user.selectOptions(screen.getByLabelText('Rule 1: comparison'), 'is');
    await user.type(screen.getByLabelText('Rule 1: value'), 'ok');
    await user.selectOptions(screen.getByLabelText('Rule 1: next step'), 'Pay');
    await user.selectOptions(screen.getByLabelText('Otherwise: next step'), 'End');

    expect(saved()).toEqual({
      router_type: 'rule',
      conditions: [{ field: 'status', operator: 'equals', value: 'ok', target: 'p' }],
      otherwise_route: 'e',
    });
  });

  it('changes the order of the rules, and removes one', async () => {
    const rule = (value: string) => ({ field: '', operator: 'contains' as const, value, target: 'p' });
    const { saved, user } = show({ conditions: [rule('one'), rule('two'), rule('three')] });
    const values = () => saved().conditions!.map((c) => c.value);

    await user.click(screen.getByRole('button', { name: 'Move rule 3 up' }));
    expect(values()).toEqual(['one', 'three', 'two']);
    await user.click(screen.getByRole('button', { name: 'Move rule 1 down' }));
    expect(values()).toEqual(['three', 'one', 'two']);
    await user.click(screen.getByRole('button', { name: 'Remove rule 2' }));
    expect(values()).toEqual(['three', 'two']);
    expect(screen.getByRole('button', { name: 'Move rule 1 up' })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Move rule 2 down' })).toBeDisabled();
  });

  it('says when a chosen step is not connected yet, and when it was deleted', async () => {
    const { user } = show({ conditions: [], otherwise_route: 'gone' });
    const otherwise = screen.getByLabelText('Otherwise: next step');
    expect(otherwise).toHaveDisplayValue('A step that was deleted');

    await user.selectOptions(otherwise, 'Ask Finance (not connected yet)');
    expect(screen.getByRole('status')).toHaveTextContent('Not connected yet: draw an arrow to Ask Finance');
  });

  it('asks for a number when it compares sizes', async () => {
    const { user } = show({ conditions: [{ field: 'total', operator: 'greater_than', value: 'much', target: 'p' }] });
    const value = screen.getByLabelText('Rule 1: value');
    expect(value).toBeInvalid();
    expect(value).toHaveAccessibleDescription('Write the number without a separator, for example 1000.');
    await user.clear(value);
    await user.type(value, '1,000');
    expect(value).toBeInvalid();
    await user.clear(value);
    await user.type(value, '1000');
    expect(value).toBeValid();
    expect(value).not.toHaveAccessibleDescription();
  });

  it('asks for the text that it looks for', () => {
    show({ conditions: [{ field: '', operator: 'contains', value: ' ', target: 'p' }] });
    expect(screen.getByLabelText('Rule 1: value')).toHaveAccessibleDescription('Write the text to look for.');
  });

  it('opens with a stored number, and with something else in place of the rules', () => {
    show({ conditions: [null, { field: 'total', operator: 'less_than', value: 5, target: 'p' }] as never });
    expect(screen.getByLabelText('Rule 1: value')).toHaveValue('5');
    expect(screen.getByLabelText('Rule 1: value')).toBeValid();
    cleanup();
    show({ conditions: 'none' as never });
    expect(screen.queryByRole('listitem')).not.toBeInTheDocument();
  });

  it('says that new rules replace the old ones', async () => {
    const { user } = show({ rules: { p: 'pay' } });
    expect(screen.getByText('This step still uses old rules. Rules you add here replace them.')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Add rule' }));
    expect(screen.queryByText(/still uses old rules/)).not.toBeInTheDocument();
  });
});
