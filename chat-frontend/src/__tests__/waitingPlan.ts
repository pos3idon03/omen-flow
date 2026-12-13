import type { DeepAgentConversation, DeepAgentPlan } from '../api/deepAgent';

/** What the server has stored of a plan that waits for its approval. */
export const waitingPlan = (plan: DeepAgentPlan, id = 'A'): DeepAgentConversation => ({
  id, title: id, status: 'planning', messages: [{
    id: 'stored-plan', conversation_id: id, role: 'assistant', content: JSON.stringify(plan), message_type: 'plan',
    metadata: { saves_approval: true }, created_at: new Date().toISOString(),
  }],
});
