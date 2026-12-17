import { describe, it, expect, vi } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import DecisionRouterFields from '../components/editor/DecisionRouterFields';
import type { NodeResponse } from '../types/node';

const node = (id: string, name: string, node_type: string) => ({ id, name, node_type } as unknown as NodeResponse);
const NODES = [node('s', 'Start', 'start'), node('r', 'Triage', 'router'), node('b', 'Billing', 'agent'), node('h', 'Helpdesk', 'agent'), node('e', 'End', 'end')];

describe('DecisionRouterFields', () => {
  it('offers only the other steps as the route for unsure answers, and saves the id of the chosen one', () => {
    const updateConfig = vi.fn();
    render(<DecisionRouterFields config={{ router_type: 'decision' }} updateConfig={updateConfig} workflowNodes={NODES} nodeName="Triage" />);

    const select = screen.getByLabelText('Route for unsure answers') as HTMLSelectElement;
    expect(Array.from(select.options).map((o) => o.text)).toEqual(['— The first connected step —', 'Billing', 'Helpdesk']);

    fireEvent.change(select, { target: { value: 'h' } });
    expect(updateConfig).toHaveBeenCalledWith('low_confidence_route', 'h');
  });

  it('keeps the threshold of the Settings until one is entered', () => {
    const updateConfig = vi.fn();
    render(<DecisionRouterFields config={{ decision_threshold: 0.8 }} updateConfig={updateConfig} nodeName="Triage" />);

    const threshold = screen.getByLabelText('Confidence threshold');
    fireEvent.change(threshold, { target: { value: '' } });
    expect(updateConfig).toHaveBeenLastCalledWith('decision_threshold', undefined);
    fireEvent.change(threshold, { target: { value: '0.9' } });
    expect(updateConfig).toHaveBeenLastCalledWith('decision_threshold', 0.9);
  });
});
