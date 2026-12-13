import { expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import AccountSecurity from '../components/settings/AccountSecurity';
import gatewayClient from '../api/gatewayClient';

const ACTIVE = 'Two-factor authentication is already active. Switch it off first.';

it('says why a second factor cannot be set up while one is active', async () => {
  vi.spyOn(gatewayClient, 'get').mockRejectedValue(new Error('offline'));
  // The whole way of the answer: the body of the server goes through the client that the page uses.
  gatewayClient.defaults.adapter = (config) => Promise.reject(Object.assign(new Error('Request failed with status code 409'), {
    config, response: { status: 409, data: { detail: ACTIVE } },
  }));
  render(<AccountSecurity />);
  await userEvent.click(screen.getByRole('button', { name: /Two-Factor/ }));
  await userEvent.click(await screen.findByRole('button', { name: 'Enable 2FA' }));
  await userEvent.type(screen.getByLabelText('Enter your password to enable 2FA'), 'right{Enter}');
  expect(await screen.findByRole('alert')).toHaveTextContent(ACTIVE);
  expect(screen.queryByAltText('TOTP QR Code')).not.toBeInTheDocument();
});
