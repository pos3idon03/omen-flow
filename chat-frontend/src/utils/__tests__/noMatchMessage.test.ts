import { buildNoMatchMessage } from '../noMatchMessage';
import type { WorkflowMatch } from '../../types/chat';

describe('buildNoMatchMessage', () => {
  it('lists available workflows with descriptions', () => {
    const workflows: WorkflowMatch[] = [
      { id: '1', name: 'Email Drafter', description: 'Drafts professional emails' },
      { id: '2', name: 'Report Generator', description: 'Creates summary reports' },
    ];

    const msg = buildNoMatchMessage(workflows);

    expect(msg).toContain("I couldn't identify a specific workflow");
    expect(msg).toContain('- **Email Drafter**: Drafts professional emails');
    expect(msg).toContain('- **Report Generator**: Creates summary reports');
    expect(msg).toContain('describe what you need');
  });

  it('shows fallback text for workflows without a description', () => {
    const workflows: WorkflowMatch[] = [
      { id: '1', name: 'Silent Worker', description: '' },
    ];

    const msg = buildNoMatchMessage(workflows);

    expect(msg).toContain('- **Silent Worker**: No description provided');
  });

  it('returns administrator message when no workflows are available', () => {
    const msg = buildNoMatchMessage([]);

    expect(msg).toContain('no workflows available');
    expect(msg).toContain('administrator');
    expect(msg).not.toContain('**');
  });

  it('lists all workflows in order', () => {
    const workflows: WorkflowMatch[] = [
      { id: 'a', name: 'Alpha', description: 'First' },
      { id: 'b', name: 'Beta', description: 'Second' },
      { id: 'c', name: 'Gamma', description: 'Third' },
    ];

    const msg = buildNoMatchMessage(workflows);

    const alphaIdx = msg.indexOf('Alpha');
    const betaIdx = msg.indexOf('Beta');
    const gammaIdx = msg.indexOf('Gamma');
    expect(alphaIdx).toBeLessThan(betaIdx);
    expect(betaIdx).toBeLessThan(gammaIdx);
  });
});
