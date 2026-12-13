import type { ApprovalMetadata } from '../types/approval';

/** What the server puts after a value that it cut. */
const CUT_BY_SERVER = /\n… \(shortened\)$/;

export function isCut(value: string): boolean {
  return CUT_BY_SERVER.test(value);
}

/** A tool keeps failing and the agent asks what to do. The answer is advice: it lets no action through. */
export function isToolFailure(metadata: ApprovalMetadata | null): boolean {
  return metadata?.question === 'tool_failure';
}

/** Whether it is about a tool, so it is answered with buttons and not with a text. */
export function isAboutTool(metadata: ApprovalMetadata | null | undefined): boolean {
  return metadata?.action_type === 'guard' || metadata?.question === 'tool_failure';
}

/** Why an action can only be rejected, or an empty text: nobody approves what they cannot see in full. */
export function whyNotApproved(metadata: ApprovalMetadata | null): string {
  const preview = metadata?.content_preview;
  if (preview?.too_long) {
    return 'This action is too long to be shown in full, so it cannot be approved. Reject it and ask for a shorter one.';
  }
  if (metadata?.action_type !== 'guard') return '';
  if (preview?.args && !Object.values(preview.args).some((value) => isCut(String(value)))) return '';
  return 'This action cannot be shown in full here, so it cannot be approved. Reject it and ask again.';
}

/** The fields with which an event asks about a tool. */
export interface ToolQuestion {
  interrupt_type?: string;
  interrupt_prompt?: string;
  tool_name?: string;
  tool_display_name?: string;
  agent_name?: string;
  /** For the list of events only: the server cuts these. */
  tool_args?: Record<string, string>;
  approval_metadata?: ApprovalMetadata;
}

/** What an event asks, in the form in which an approval stores it. Null when it is not about a tool. */
export function toolQuestionOf(event: ToolQuestion): ApprovalMetadata | null {
  const { approval_metadata: metadata, tool_name, tool_display_name, agent_name } = event;
  if (event.interrupt_type === 'tool_failure') {
    return { ...metadata, question: 'tool_failure', tool_name, failure: event.interrupt_prompt };
  }
  if (event.interrupt_type !== 'guard' && !tool_name) return null;
  return { tool_name, tool_display_name, agent_name, ...metadata, action_type: 'guard' };
}
