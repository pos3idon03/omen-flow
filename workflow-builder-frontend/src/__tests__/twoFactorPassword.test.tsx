import { beforeEach, describe, expect, it } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import AccountSecurity from '../components/settings/AccountSecurity';
import gatewayClient from '../api/gatewayClient';

const SETUP = { qr_code_uri: 'data:image/png;base64,iVBORw0KGgo=', secret: 'JBSWY3DPEHPK3PXP', recovery_codes: ['one', 'two'] };

let enabled: boolean;
let sent: [string, unknown][];

beforeEach(() => {
  enabled = false;
  sent = [];
  // Below the client, so that the body and the sentence of the server go the whole way.
  gatewayClient.defaults.adapter = async (config) => {
    const answer = (status: number, data: unknown) => ({ status, data, statusText: '', headers: {}, config });
    const route = `${config.method} ${config.url}`;
    if (route === 'get /auth/2fa/status') return answer(200, { enabled, recovery_codes_remaining: 8 });
    const body = JSON.parse(config.data ?? 'null');
    sent.push([route, body]);
    const isCode = route === 'post /auth/2fa/verify-setup';
    if (isCode ? body.code !== '123456' : body?.password !== 'right') {
      throw Object.assign(new Error('Request failed with status code 400'), {
        config, response: answer(400, { detail: isCode ? 'Invalid verification code' : 'Invalid password' }),
      });
    }
    return answer(200, route === 'post /auth/2fa/setup' ? SETUP : { detail: 'ok' });
  };
});

const button = (name: string) => screen.findByRole('button', { name });
const openSection = async () => {
  render(<AccountSecurity />);
  await userEvent.click(await screen.findByRole('button', { name: /^Two-Factor/ }));
};

describe.each([
  [false, 'Enable 2FA', 'Enter your password to enable 2FA', 'post /auth/2fa/setup'],
  [true, 'Disable 2FA', 'Enter your password to disable 2FA', 'delete /auth/2fa'],
])('two-factor authentication, on: %s', (isOn, name, label, route) => {
  beforeEach(async () => {
    enabled = isOn;
    await openSection();
    await userEvent.click(await button(name));
  });

  it('asks for the password before anything is sent', () => {
    const field = screen.getByLabelText(label);
    expect(field).toHaveFocus();
    expect(field).toHaveAttribute('type', 'password');
    expect(field).toHaveAttribute('autocomplete', 'current-password');
    expect(sent).toEqual([]);
    expect(screen.queryByAltText('TOTP QR Code')).not.toBeInTheDocument();
  });

  it('says at the field that the password is wrong, and takes the next one', async () => {
    const field = screen.getByLabelText(label);
    await userEvent.type(field, 'wrong{Enter}');
    expect(await screen.findByRole('alert')).toHaveTextContent('Invalid password');
    expect(field).toBeInTheDocument();
    expect(field).toHaveFocus();
    expect(field).toHaveAccessibleDescription('Invalid password');

    await userEvent.clear(field);
    await userEvent.type(field, 'right{Enter}');
    await screen.findByRole('button', { name: isOn ? 'Enable 2FA' : 'Continue' });
    expect(field).not.toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    expect(sent).toEqual([[route, { password: 'wrong' }], [route, { password: 'right' }]]);
  });

  it('forgets the password on Cancel, and the focus is on the button again', async () => {
    await userEvent.type(screen.getByLabelText(label), 'right');
    await userEvent.click(await button('Cancel'));
    expect(await button(name)).toHaveFocus();
    await userEvent.click(await button(name));
    expect(screen.getByLabelText(label)).toHaveValue('');
    expect(sent).toEqual([]);
  });
});

const title = (name: string) => screen.findByRole('heading', { name });

it('says with the focus which step the person is at', async () => {
  await openSection();
  await userEvent.click(await button('Enable 2FA'));
  await userEvent.type(screen.getByLabelText(/Enter your password/), 'right{Enter}');
  expect(await title('Scan the QR code')).toHaveFocus();
  await userEvent.click(await button('Continue'));
  expect(await title('Confirm with a code')).toHaveFocus();
  await userEvent.click(await button('Back'));
  expect(await title('Scan the QR code')).toHaveFocus();
  await userEvent.click(await button('Continue'));
  await userEvent.type(screen.getByLabelText('Verification Code'), '123456{Enter}');
  expect(await title('Two-factor authentication is enabled')).toHaveFocus();
  expect(screen.getByText(/2 recovery codes remaining/)).toBeInTheDocument();
});

it('leaves the focus where it is when the page is opened', async () => {
  enabled = true;
  await openSection();
  expect(await title('Two-factor authentication is enabled')).not.toHaveFocus();
});

it('says at the field that the code is wrong, and takes the next one', async () => {
  await openSection();
  await userEvent.click(await button('Enable 2FA'));
  await userEvent.type(screen.getByLabelText(/Enter your password/), 'right{Enter}');
  await userEvent.click(await button('Continue'));
  const field = screen.getByLabelText('Verification Code');
  expect(field).toHaveAttribute('autocomplete', 'one-time-code');
  expect(field).toHaveAttribute('inputmode', 'numeric');
  await userEvent.type(field, '000000');
  await userEvent.click(await button('Verify & Enable'));
  expect(await screen.findByRole('alert')).toHaveTextContent('Invalid verification code');
  expect(field).toHaveFocus();
  expect(field).toBeInvalid();
  expect(field).toHaveAccessibleDescription('Invalid verification code');
  await userEvent.clear(field);
  await userEvent.type(field, '123456{Enter}');
  expect(await title('Two-factor authentication is enabled')).toBeInTheDocument();
});

it('forgets the password after it was used', async () => {
  await openSection();
  await userEvent.click(await button('Enable 2FA'));
  await userEvent.type(screen.getByLabelText(/Enter your password/), 'right{Enter}');
  expect(await screen.findByAltText('TOTP QR Code')).toBeInTheDocument();
  await userEvent.click(await button('Continue'));
  await userEvent.type(screen.getByPlaceholderText('000000'), '123456{Enter}');
  await userEvent.click(await button('Disable 2FA'));
  expect(screen.getByLabelText(/Enter your password/)).toHaveValue('');
  await userEvent.type(screen.getByLabelText(/Enter your password/), 'right{Enter}');
  await userEvent.click(await button('Enable 2FA'));
  expect(screen.getByLabelText(/Enter your password/)).toHaveValue('');
});

it.each(['Current Password', 'New Password', 'Confirm New Password'])('names the field %s', async (label) => {
  render(<AccountSecurity />);
  await userEvent.click(await screen.findByRole('button', { name: /^Change Password/ }));
  expect(screen.getByLabelText(label)).toHaveAttribute('type', 'password');
});
