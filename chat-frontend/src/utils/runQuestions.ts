import type { ReviewState } from '../api/waitForReviewer';
import type { ApprovalMetadata } from '../types/approval';
import { toolQuestionOf, type ToolQuestion } from './actionReview';

/** The last event of a run. Nothing follows it on the same stream: after a question or a proposal the person goes on with a new run. */
export const LAST_EVENTS = new Set(['done', 'interrupted', 'interrupt', 'terminated', 'error', 'route_proposal']);

export function isLastEvent(type: string): boolean {
  return LAST_EVENTS.has(type);
}

/** Whether a reviewer answers this question, so the person in the chat can only wait. */
export function isForReviewer(channel: unknown): boolean {
  return channel === 'slack' || channel === 'approvals_page';
}

/** An open question, whether its event or a refused answer brought it. */
export interface Question {
  /** Names the question in the answer to it. */
  id?: string;
  metadata: ApprovalMetadata | null;
  /** What is asked, with what it is about. A tool is shown from `metadata` instead. */
  text: string;
  /** The arguments as the event lists them: the server cuts them, so they are shown only without the whole ones. */
  listed?: Record<string, string>;
  forReviewer: boolean;
  /** The run that goes on after the reviewer's answer. Without it the rest cannot be shown here. */
  runId?: string;
  /** Set by the screen that follows `runId`. */
  state?: ReviewState;
}

interface QuestionEvent extends ToolQuestion {
  interrupt_id?: string;
  interrupt_content?: string;
  notification_channel?: string;
  resume_run_id?: string;
}

/** The question in an `interrupt` or `guard_pending` event. */
export function questionOf(event: QuestionEvent): Question {
  return {
    id: event.interrupt_id,
    metadata: toolQuestionOf(event) ?? event.approval_metadata ?? null,
    text: [event.interrupt_prompt, event.interrupt_content].filter(Boolean).join('\n\n'),
    listed: event.tool_args,
    forReviewer: isForReviewer(event.notification_channel),
    runId: event.resume_run_id,
  };
}

const OUTDATED = new Set(['no_question_waiting', 'question_not_shown', 'waiting_for_reviewer']);

interface Refusal {
  code?: string;
  /** Absent when this person may not read it. */
  question?: QuestionEvent;
}

/** Whether a refused answer or an error event says that the open question is not the one on the screen, or that none is. */
export function isQuestionOutdated(reason: unknown): boolean {
  return OUTDATED.has((reason as Refusal | null)?.code ?? '');
}

/** The question to show after a refused answer or an error event: `current`, the one that is open instead, or none. */
export function afterRefusal(current: Question | null, reason: unknown): Question | null {
  if (!isQuestionOutdated(reason)) return current;
  const { code, question } = reason as Refusal;
  // The refusal does not say what the reviewer is asked.
  if (code === 'waiting_for_reviewer') return { metadata: null, text: '', forReviewer: true };
  return code === 'question_not_shown' && question ? questionOf(question) : null;
}

/**
 * The text that stays in the box after a refusal. A bare approval goes when another question is shown:
 * it was not meant for that one, and later it would be a message of its own.
 */
export function keptText(text: string, reason: unknown): string {
  return /^(approved?|yes|true)[ .!,]*$/i.test(text.trim()) && afterRefusal(null, reason) ? '' : text;
}

export const ANSWERED_LONG_AGO = 'A reviewer has answered this. What came of it cannot be shown here any more.';
export const TIMED_OUT = 'Nobody answered this in time. What came of it cannot be shown here any more.';
export const LEFT_QUESTION = 'You left this question. A reviewer can still answer it under Approvals.';
