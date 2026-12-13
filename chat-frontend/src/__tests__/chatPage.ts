import type { Conversation } from '../types/chat';
import { useChatStore } from '../stores/chatStore';
import { dropRuns } from '../stores/runTurn';

export const CONVERSATION: Conversation = {
  id: 'c1', title: 'Memo', mode: 'manual', workflowId: 'wf', threadId: 'thread-1', messages: [], createdAt: '2026-12-01T10:00:00Z',
};
export const AGENT_CONVERSATION: Conversation = {
  ...CONVERSATION, workflowId: undefined, conversationType: 'agent', agentId: 'a1',
};

const before = useChatStore.getState();

/** A page that was just opened and has loaded nothing. */
export function emptyPage() {
  dropRuns();
  useChatStore.setState({ ...before, runningConversationIds: new Set() }, true);
}

/** A page that was just opened with this conversation. What the server has stored stays. */
export async function openPage(conversation: Conversation, ...others: Conversation[]) {
  dropRuns();
  useChatStore.setState({
    ...before, conversations: [conversation, ...others].map((c) => ({ ...c, messages: [] })),
    activeConversationId: conversation.id, runningConversationIds: new Set(), selectedJobPositionId: 'jp',
    selectedWorkflowId: conversation.workflowId ?? null, selectedAgentId: conversation.agentId ?? null,
    positionMode: conversation.agentId ? 'agents' : 'workflows',
  }, true);
  await useChatStore.getState().switchConversation(conversation.id);
}

export const contents = (id = 'c1') =>
  useChatStore.getState().conversations.find((c) => c.id === id)!.messages.map((m) => `${m.role}: ${m.content}`);
