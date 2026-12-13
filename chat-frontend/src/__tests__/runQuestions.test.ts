import { describe, it, expect } from 'vitest';
import { afterRefusal, keptText, questionOf } from '../utils/runQuestions';
import {
  failureEvent, guardEvent, notShownBody, openQuestion, PARTLY_DONE, REVIEW, reviewerWaitsEvent,
} from './approvalRow';

const OLD = questionOf({ ...guardEvent({ to: 'board' }), interrupt_id: 'i-old' });
const OPEN = openQuestion({ to: 'the press' });

describe('questionOf', () => {
  it('reads a tool that the person here decides about', () => {
    const event = guardEvent({ to: 'board' });
    expect(questionOf(event)).toEqual({
      id: 'i1', metadata: event.approval_metadata, text: 'Writer wants to send memo', listed: { to: 'board' },
      forReviewer: false, runId: undefined,
    });
  });

  it.each(['slack', 'approvals_page'])('reads who answers and where it goes on: %s', (notification_channel) => {
    expect(questionOf({ ...failureEvent, notification_channel, resume_run_id: 'r9' })).toMatchObject({
      id: 'i2', forReviewer: true, runId: 'r9', metadata: { question: 'tool_failure', tool_name: 'create_note' },
    });
  });

  it('reads the instruction of a human step with its content and its warning', () => {
    expect(questionOf({
      interrupt_id: 'i3', interrupt_type: 'input', interrupt_prompt: 'Check the numbers', interrupt_content: 'Draft: 12',
      notification_channel: 'chat', approval_metadata: { ...REVIEW, note: PARTLY_DONE },
    })).toMatchObject({
      text: 'Check the numbers\n\nDraft: 12', metadata: { action_type: 'input', note: PARTLY_DONE }, forReviewer: false,
    });
  });
});

describe('afterRefusal', () => {
  it('keeps the old question after any other refusal', () => {
    expect(afterRefusal(OLD, new Error('This conversation is busy.'))).toBe(OLD);
    expect(afterRefusal(null, new Error('busy'))).toBeNull();
  });

  it('gives the one that is open instead', () => {
    expect(afterRefusal(OLD, notShownBody(OPEN))).toEqual(questionOf(OPEN));
  });

  it.each([
    ['it may not be read', notShownBody()],
    ['none is open', { code: 'no_question_waiting' }],
  ])('gives none when %s', (_why, reason) => {
    expect(afterRefusal(OLD, reason)).toBeNull();
  });

  it('gives an unknown question for a reviewer, and nothing of the old one', () => {
    expect(afterRefusal(OLD, reviewerWaitsEvent)).toEqual({ metadata: null, text: '', forReviewer: true });
  });
});

describe('keptText', () => {
  it.each(['yes', ' Yes ', 'approve', 'APPROVED', 'true', 'yes.', 'Approved!', 'yes ,'])('drops %j when another question is shown', (text) => {
    expect(keptText(text, notShownBody(OPEN))).toBe('');
    expect(keptText(text, reviewerWaitsEvent)).toBe('');
  });

  it('keeps every other text, and an approval when no question is shown', () => {
    expect(keptText('yes, and add the date', notShownBody(OPEN))).toBe('yes, and add the date');
    expect(keptText('no', notShownBody(OPEN))).toBe('no');
    expect(keptText('yes', notShownBody())).toBe('yes');
    expect(keptText('yes', new Error('busy'))).toBe('yes');
  });
});
