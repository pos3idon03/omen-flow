/** Which workflow was made from which proposal, so that nobody makes a second one unawares. In this tab only. */
const keyOf = (conversationId: string) => `created-workflows:${conversationId}`;

function allOf(conversationId: string): Record<string, string> {
  try {
    return JSON.parse(sessionStorage.getItem(keyOf(conversationId)) ?? '{}');
  } catch {
    return {};
  }
}

/** The workflow that was last made from the proposal in this message. */
export function createdFrom(conversationId: string | null, messageId: string | undefined): string | undefined {
  return conversationId && messageId ? allOf(conversationId)[messageId] : undefined;
}

export function noteCreated(conversationId: string, messageId: string, workflowId: string): void {
  try {
    sessionStorage.setItem(keyOf(conversationId), JSON.stringify({ ...allOf(conversationId), [messageId]: workflowId }));
  } catch {
    // No storage: then only the report says that it is there.
  }
}
