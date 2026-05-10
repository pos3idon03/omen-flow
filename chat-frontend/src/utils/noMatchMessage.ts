import type { WorkflowMatch } from '../types/chat';

export function buildNoMatchMessage(available: WorkflowMatch[]): string {
  if (available.length > 0) {
    const workflowList = available
      .map((wf) => `- **${wf.name}**: ${wf.description || 'No description provided'}`)
      .join('\n');
    return (
      "I couldn't identify a specific workflow for your request. " +
      "Here are the workflows I can help you with:\n\n" +
      workflowList +
      "\n\nFeel free to describe what you need and I'll match you with the right one!"
    );
  }
  return (
    "There are no workflows available at the moment. " +
    "Please contact your administrator to set up workflows."
  );
}
