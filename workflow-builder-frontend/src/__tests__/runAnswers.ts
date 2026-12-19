import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';

/** One real sample of what the server answers about a run. The tests of the backend hold the same file to its code. */
export const answers = JSON.parse(
  readFileSync(resolve(__dirname, '../../../workflow-builder-backend/tests/fixtures/run_answers.json'), 'utf8'),
);
