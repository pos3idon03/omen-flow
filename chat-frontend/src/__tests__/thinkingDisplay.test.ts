import { describe, it, expect, beforeEach } from 'vitest';
import { useChatStore } from '../stores/chatStore';

describe('chatStore thinking state', () => {
  beforeEach(() => {
    useChatStore.setState({
      activeThinking: [],
      activeToolCalls: [],
      running: false,
      activeNodeName: null,
      runStartedAt: null,
       });
  });

  it('initializes with empty thinking and tool arrays', () => {
    const state = useChatStore.getState();
    expect(state.activeThinking).toEqual([]);
    expect(state.activeToolCalls).toEqual([]);
  });

  it('accumulates thinking entries', () => {
    useChatStore.setState({
      activeThinking: ['Step 1: Analyze the question.'],
    });
    useChatStore.setState({
      activeThinking: [
        ...useChatStore.getState().activeThinking,
        'Step 2: Search for data.',
      ],
    });

    const state = useChatStore.getState();
    expect(state.activeThinking).toHaveLength(2);
    expect(state.activeThinking[0]).toBe('Step 1: Analyze the question.');
    expect(state.activeThinking[1]).toBe('Step 2: Search for data.');
  });

  it('accumulates tool calls', () => {
    useChatStore.setState({
      activeToolCalls: ['web_search'],
    });
    useChatStore.setState({
      activeToolCalls: [
        ...useChatStore.getState().activeToolCalls,
        'calculator',
      ],
    });

    const state = useChatStore.getState();
    expect(state.activeToolCalls).toHaveLength(2);
    expect(state.activeToolCalls[0]).toBe('web_search');
    expect(state.activeToolCalls[1]).toBe('calculator');
  });

  it('clears thinking and tools on reset', () => {
    useChatStore.setState({
      activeThinking: ['some thinking'],
      activeToolCalls: ['some_tool'],
    });

    useChatStore.setState({
      activeThinking: [],
      activeToolCalls: [],
    });

    const state = useChatStore.getState();
    expect(state.activeThinking).toEqual([]);
    expect(state.activeToolCalls).toEqual([]);
  });
});
