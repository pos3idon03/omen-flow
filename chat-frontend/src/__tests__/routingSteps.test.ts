import { describe, it, expect, beforeEach } from 'vitest';
import { useChatStore } from '../stores/chatStore';

describe('chatStore routing steps state', () => {
  beforeEach(() => {
    useChatStore.setState({
      activeRoutingSteps: [],
      activeDocumentProgress: null,
      expectedDuration: null,
      completionData: null,
    });
  });

  it('initializes with empty routing steps', () => {
    const state = useChatStore.getState();
    expect(state.activeRoutingSteps).toEqual([]);
    expect(state.activeDocumentProgress).toBeNull();
    expect(state.expectedDuration).toBeNull();
    expect(state.completionData).toBeNull();
  });

  it('accumulates routing steps', () => {
    useChatStore.setState({
      activeRoutingSteps: [
        { step: 'analyzing', detail: 'Analyzing…', stepNumber: 1, totalSteps: 3, status: 'active' as const },
      ],
    });

    const steps = useChatStore.getState().activeRoutingSteps;
    expect(steps).toHaveLength(1);
    expect(steps[0].step).toBe('analyzing');
    expect(steps[0].status).toBe('active');
  });

  it('transitions routing steps from active to completed', () => {
    useChatStore.setState({
      activeRoutingSteps: [
        { step: 'analyzing', detail: 'Analyzing…', stepNumber: 1, totalSteps: 3, status: 'completed' as const },
        { step: 'evaluating', detail: 'Evaluating…', stepNumber: 2, totalSteps: 3, status: 'active' as const },
      ],
    });

    const steps = useChatStore.getState().activeRoutingSteps;
    expect(steps).toHaveLength(2);
    expect(steps[0].status).toBe('completed');
    expect(steps[1].status).toBe('active');
  });

  it('sets expected duration', () => {
    useChatStore.setState({ expectedDuration: 450_000 });
    expect(useChatStore.getState().expectedDuration).toBe(450_000);
  });

  it('stores completion data', () => {
    useChatStore.setState({
      completionData: { actualDuration: 120_000, stepsCount: 3, expectedDuration: 150_000 },
    });
    const data = useChatStore.getState().completionData;
    expect(data).not.toBeNull();
    expect(data!.actualDuration).toBe(120_000);
    expect(data!.stepsCount).toBe(3);
    expect(data!.expectedDuration).toBe(150_000);
  });

  it('sets document progress', () => {
    useChatStore.setState({
      activeDocumentProgress: [{
        filename: 'test.pdf',
        step: 'reading_pages',
        progress: 0.5,
        page: 3,
        totalPages: 6,
        method: 'pymupdf',
        done: false,
      }],
    });
    const progress = useChatStore.getState().activeDocumentProgress?.[0];
    expect(progress).toBeDefined();
    expect(progress!.filename).toBe('test.pdf');
    expect(progress!.progress).toBe(0.5);
  });

  it('clears routing steps on clearAll', () => {
    useChatStore.setState({
      activeRoutingSteps: [
        { step: 'analyzing', detail: 'Analyzing…', stepNumber: 1, totalSteps: 3, status: 'active' as const },
      ],
      expectedDuration: 60_000,
      completionData: { actualDuration: 30_000, stepsCount: 2, expectedDuration: 60_000 },
    });

    useChatStore.getState().clearAll();

    const state = useChatStore.getState();
    expect(state.activeRoutingSteps).toEqual([]);
    expect(state.expectedDuration).toBeNull();
    expect(state.completionData).toBeNull();
  });
});
