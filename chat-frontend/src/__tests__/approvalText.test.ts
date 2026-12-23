import { afterEach, describe, expect, it, vi } from 'vitest';
import type { Approval } from '../types/approval';
import { deadlineOf, descriptionOf, whoAnswers } from '../utils/approvalText';

const approval = (fields: Partial<Approval>) => ({ description: '', metadata: null, ...fields }) as Approval;

it.each([
  [{ operational_role_id: 'r1', operational_role_name: 'Legal' }, 'A member of Legal answers this.'],
  [{ operational_role_id: 'r1' }, 'A member of the chosen role answers this.'],
  [{}, 'Anyone with the Builder role can answer this.'],
])('says who answers (%j)', (fields, text) => {
  expect(whoAnswers(approval(fields))).toBe(text);
});

it.each([
  ['Careful.', 'Careful.\n\nSend it?', 'Send it?'],
  ['Careful.', 'Careful. Send it?', 'Careful. Send it?'],
  [undefined, 'Send it?', 'Send it?'],
])('takes only the warning %j off the description', (note, description, text) => {
  expect(descriptionOf(approval({ description, metadata: { note } as Approval['metadata'] }))).toBe(text);
});

describe('the deadline', () => {
  afterEach(() => void vi.useRealTimers());

  // Without a zone it is the time of this computer, so the text is the same everywhere.
  it.each([
    ['is ahead', '2026-03-16T15:30:00', /^Expires Mar 16, 3:30\sPM$/],
    ['is in another year', '2027-03-01T09:00:00', /^Expires Mar 1, 2027, 9:00\sAM$/],
    ['has passed', '2026-03-15T11:59:00', /^Time to answer ended Mar 15, 11:59\sAM$/],
    ['is not set', null, /^$/],
    ['is not sent by an older server', undefined, /^$/],
  ])('%s', (_what, expires_at, text) => {
    vi.useFakeTimers({ now: new Date('2026-03-15T12:00:00') });
    expect(deadlineOf(approval({ status: 'pending', expires_at }))).toMatch(text);
  });

  it('is not shown of a request that was answered', () => {
    expect(deadlineOf(approval({ status: 'approved', expires_at: '2999-03-16T15:30:00' }))).toBe('');
  });
});
