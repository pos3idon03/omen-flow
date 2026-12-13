import { expect, it } from 'vitest';
import type { Approval } from '../types/approval';
import { descriptionOf, whoAnswers } from '../utils/approvalText';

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
