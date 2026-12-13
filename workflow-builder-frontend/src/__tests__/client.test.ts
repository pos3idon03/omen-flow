import { expect, it } from 'vitest';
import apiClient from '../api/client';
import { isLost, isRefused } from '../utils/failedRequest';

const request = (failure: object) => apiClient.get('/x', {
  adapter: (config) => Promise.reject(Object.assign(new Error('Network Error'), { config, ...failure })),
}).catch((err) => err);

it('an error has the status of the reply, so that a refusal is told from a lost connection', async () => {
  const refused = await request({ response: { status: 409, data: { detail: 'No.', code: 'x' } } });
  expect(refused).toMatchObject({ message: 'No.', status: 409, code: 'x' });
  expect([isRefused(refused), isLost(refused)]).toEqual([true, false]);
  const lost = await request({ code: 'ERR_NETWORK' });
  expect([isRefused(lost), isLost(lost)]).toEqual([false, true]);
});
