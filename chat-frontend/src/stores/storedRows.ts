import type { MessageRecord } from '../api/history';
import type { ChatMessage, WorkflowMatch } from '../types/chat';
import type { Attachment, QuestionFields } from '../types/execution';
import { questionOf } from '../utils/runQuestions';

export function shownFields(fields: QuestionFields): Partial<ChatMessage> {
  return {
    interruptNode: fields.interrupt_node,
    interruptContent: fields.interrupt_content,
    interruptType: fields.interrupt_type,
    notificationChannel: fields.notification_channel,
  };
}

/** The message of a question from its stored fields. The arguments of a tool are not stored. */
function restoredQuestion(prompt: string, saved: Record<string, unknown>): Partial<ChatMessage> {
  const text = (key: string) => (typeof saved[key] === 'string' && saved[key] ? (saved[key] as string) : undefined);
  const fields: QuestionFields = {
    interrupt_id: text('interrupt_id'),
    interrupt_prompt: prompt,
    interrupt_node: text('interrupt_node'),
    interrupt_content: text('interrupt_content'),
    interrupt_type: text('interrupt_type'),
    notification_channel: text('notification_channel'),
    resume_run_id: text('resume_run_id'),
  };
  return {
    ...shownFields(fields),
    question: questionOf(fields),
    askedBy: { agentId: text('agent_id'), workflowId: text('workflow_id') },
    closedReason: text('closed_reason'),
  };
}

/** The message of a proposed workflow, from its event or from the metadata of its row. */
export function proposed(fields: { matched_workflow?: WorkflowMatch; alternatives?: WorkflowMatch[] }): Partial<ChatMessage> & { content: string } {
  const { matched_workflow: matchedWorkflow, alternatives = [] } = fields;
  return {
    // Only later, when something else came after it.
    content: `The workflow "${matchedWorkflow?.name ?? ''}" was suggested. It was not started.`,
    proposal: matchedWorkflow && { matchedWorkflow, alternatives },
  };
}

/** The rows whose text this page has put back into the message box. It is not shown a second time. */
export const givenBack = new Set<string>();

export function toMessages(records: MessageRecord[]): ChatMessage[] {
  const msgs: ChatMessage[] = [];
  for (const r of records) {
    const metadata = r.metadata as Record<string, unknown> | null | undefined;
    const notStarted = r.message_type === 'withdrawn';
    // Without a reason the text went back to the person.
    if (notStarted && (!metadata?.error || givenBack.has(r.id))) continue;
    const queryAttachments = metadata?.query_attachments as Attachment[] | undefined;
    msgs.push({
      id: `${r.id}-q`,
      role: 'user',
      content: r.query,
      attachments: Array.isArray(queryAttachments) ? queryAttachments : undefined,
      timestamp: r.created_at,
      recordId: r.id,
      ...(notStarted ? { notStarted } : {}),
    });
    if (notStarted) {
      msgs.push({
        id: `${r.id}-r`, role: 'system', content: `Not started: ${metadata!.error}`, timestamp: r.created_at, recordId: r.id, notStarted,
      });
      continue;
    }
    // Its answer is not there yet, or is a plan, which has a page of its own.
    if (r.message_type === 'pending' || r.message_type === 'message') continue;
    const isClarifier = r.message_type === 'clarifier';
    const isSystemReply = ['error', 'terminated', 'dismissed', 'route_proposal'].includes(r.message_type);
    const responseAttachments = metadata?.response_attachments as Attachment[] | undefined;
    msgs.push({
      id: `${r.id}-r`,
      role: isClarifier ? 'interrupt' : isSystemReply ? 'system' : 'assistant',
      content: r.response,
      timestamp: r.created_at,
      workflowName: r.workflow_name ?? undefined,
      runSummary: typeof metadata?.run_summary === 'string' ? metadata.run_summary : undefined,
      attachments: Array.isArray(responseAttachments) && responseAttachments.length > 0
        ? responseAttachments : undefined,
      ...(isClarifier ? restoredQuestion(r.response, metadata ?? {}) : {}),
      ...(r.message_type === 'route_proposal' ? proposed(metadata ?? {}) : {}),
      recordId: r.id,
    });
  }
  return msgs;
}

/** The plan of a conversation. Each message that came after it names it. */
export function planIdOf(records: MessageRecord[]): string | undefined {
  const ids = records.map((r) => r.metadata?.plan_id).filter((id) => typeof id === 'string');
  return ids[ids.length - 1] as string | undefined;
}

/** The run that a row waits for: the one at work on it, or the one that goes on after a reviewer's answer. */
export function runOf({ message_type: type, metadata }: MessageRecord): string | undefined {
  const id = type === 'pending' ? metadata?.run_id : type === 'clarifier' ? metadata?.resume_run_id : undefined;
  return typeof id === 'string' ? id : undefined;
}

/**
 * The messages of a conversation after its latest rows were read. They take the place of what is here from the
 * first of them on. What no row holds stays, and so does a message that says the same: a question that came as
 * an event knows more than its row.
 */
export function merged(here: ChatMessage[], rows: MessageRecord[]): ChatMessage[] {
  const ids = new Set<string | undefined>(rows.map((r) => r.id));
  const latest = toMessages(rows).map((m) => {
    const same = here.find((known) =>
      known.recordId === m.recordId && known.role === m.role
      && (m.question ? known.question?.id === m.question.id : known.content === m.content));
    // It can have been closed on another page.
    if (!same) return m;
    return m.closedReason && !same.closedReason ? { ...same, closedReason: m.closedReason } : same;
  });
  const first = here.findIndex((m) => ids.has(m.recordId));
  if (first < 0) return [...here.filter((m) => m.recordId), ...latest, ...here.filter((m) => !m.recordId)];
  return [...here.slice(0, first), ...latest, ...here.slice(first).filter((m) => !ids.has(m.recordId))];
}
