import { expect, it } from 'vitest';
import { LAST_EVENTS } from '../utils/runQuestions';
import { answers } from './runAnswers';

it('a run ends here with the same events as on the server', () => {
  expect([...LAST_EVENTS].sort()).toEqual([...answers.last_events].sort());
});
