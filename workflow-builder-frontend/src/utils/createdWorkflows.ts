import { recall, remember } from './tabMemory';

/** Which workflow was made from which proposal, so that nobody makes a second one unawares. In this tab only. */
const keyOf = (conversationId: string) => `created-workflows:${conversationId}`;

/** The workflow that was last made from the proposal in this message. */
export function createdFrom(conversationId: string | null, messageId: string | undefined): string | undefined {
  return conversationId && messageId ? recall<Record<string, string>>(keyOf(conversationId))[messageId] : undefined;
}

export function noteCreated(conversationId: string, messageId: string, workflowId: string): void {
  remember<Record<string, string>>(keyOf(conversationId), { [messageId]: workflowId });
}
