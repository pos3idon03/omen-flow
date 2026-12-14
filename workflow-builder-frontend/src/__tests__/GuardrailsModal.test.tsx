import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import GuardrailsModal from '../components/dashboard/GuardrailsModal';
import type { PIIGuardConfig } from '../types/workflow';

const DISABLED_CONFIG: PIIGuardConfig = {
  enabled: false,
  strategy: 'redact',
  pii_types: ['email', 'credit_card', 'phone', 'ssn', 'ip', 'api_key'],
  apply_to_input: true,
  apply_to_output: false,
  whitelisted_emails: [],
};

const ENABLED_CONFIG: PIIGuardConfig = {
  enabled: true,
  strategy: 'mask',
  pii_types: ['email', 'phone'],
  apply_to_input: true,
  apply_to_output: true,
  whitelisted_emails: ['safe@company.com'],
};

describe('GuardrailsModal', () => {
  const onClose = vi.fn();
  const onSave = vi.fn();

  beforeEach(() => {
    vi.clearAllMocks();
    onSave.mockResolvedValue(undefined);
  });

  it('renders nothing when closed', () => {
    const { container } = render(
      <GuardrailsModal
        open={false}
        onClose={onClose}
        onSave={onSave}
        currentConfig={null}
      />
    );
    expect(container.innerHTML).toBe('');
  });

  it('renders title when open', () => {
    render(
      <GuardrailsModal
        open={true}
        onClose={onClose}
        onSave={onSave}
        currentConfig={null}
      />
    );
    expect(screen.getByText('PII Guardrails')).toBeInTheDocument();
  });

  it('shows master toggle when open', () => {
    render(
      <GuardrailsModal
        open={true}
        onClose={onClose}
        onSave={onSave}
        currentConfig={null}
      />
    );
    expect(screen.getByText('Enable PII guardrails')).toBeInTheDocument();
  });

  it('hides detailed options when disabled', () => {
    render(
      <GuardrailsModal
        open={true}
        onClose={onClose}
        onSave={onSave}
        currentConfig={DISABLED_CONFIG}
      />
    );
    expect(screen.queryByText('Strategy')).not.toBeInTheDocument();
    expect(screen.queryByText('PII types to detect')).not.toBeInTheDocument();
  });

  it('shows detailed options when enabled', () => {
    render(
      <GuardrailsModal
        open={true}
        onClose={onClose}
        onSave={onSave}
        currentConfig={ENABLED_CONFIG}
      />
    );
    expect(screen.getByText('Strategy')).toBeInTheDocument();
    expect(screen.getByText('PII types to detect')).toBeInTheDocument();
    expect(screen.getByText('Scan direction')).toBeInTheDocument();
    expect(screen.getByText('Whitelisted emails')).toBeInTheDocument();
  });

  it('displays existing whitelisted emails as chips', () => {
    render(
      <GuardrailsModal
        open={true}
        onClose={onClose}
        onSave={onSave}
        currentConfig={ENABLED_CONFIG}
      />
    );
    expect(screen.getByText('safe@company.com')).toBeInTheDocument();
  });

  it('calls onClose when Cancel is clicked', async () => {
    const user = userEvent.setup();
    render(
      <GuardrailsModal
        open={true}
        onClose={onClose}
        onSave={onSave}
        currentConfig={null}
      />
    );
    await user.click(screen.getByText('Cancel'));
    expect(onClose).toHaveBeenCalledOnce();
  });

  it('calls onSave with config when Save is clicked', async () => {
    const user = userEvent.setup();
    render(
      <GuardrailsModal
        open={true}
        onClose={onClose}
        onSave={onSave}
        currentConfig={null}
      />
    );
    await user.click(screen.getByText('Save'));
    expect(onSave).toHaveBeenCalledOnce();
    const savedConfig = onSave.mock.calls[0][0] as PIIGuardConfig;
    expect(savedConfig.enabled).toBe(true);
  });

  it('toggles enabled state and shows details', async () => {
    const user = userEvent.setup();
    render(
      <GuardrailsModal
        open={true}
        onClose={onClose}
        onSave={onSave}
        currentConfig={DISABLED_CONFIG}
      />
    );
    expect(screen.queryByText('Strategy')).not.toBeInTheDocument();

    const toggle = screen.getByRole('switch');
    await user.click(toggle);

    expect(screen.getByText('Strategy')).toBeInTheDocument();
  });

  it('loads currentConfig values when opened', () => {
    render(
      <GuardrailsModal
        open={true}
        onClose={onClose}
        onSave={onSave}
        currentConfig={ENABLED_CONFIG}
      />
    );
    const strategySelect = screen.getByLabelText('Strategy') as HTMLSelectElement;
    expect(strategySelect.value).toBe('mask');
  });

  it('adds a whitelisted email via input + Enter', async () => {
    const user = userEvent.setup();
    render(
      <GuardrailsModal
        open={true}
        onClose={onClose}
        onSave={onSave}
        currentConfig={{ ...ENABLED_CONFIG, whitelisted_emails: [] }}
      />
    );

    const input = screen.getByPlaceholderText('user@example.com');
    await user.type(input, 'new@test.com{Enter}');

    expect(screen.getByText('new@test.com')).toBeInTheDocument();
  });

  it('removes a whitelisted email chip', async () => {
    const user = userEvent.setup();
    render(
      <GuardrailsModal
        open={true}
        onClose={onClose}
        onSave={onSave}
        currentConfig={ENABLED_CONFIG}
      />
    );

    expect(screen.getByText('safe@company.com')).toBeInTheDocument();

    const chip = screen.getByText('safe@company.com').closest('span')!;
    const removeBtn = within(chip).getByRole('button');
    await user.click(removeBtn);

    expect(screen.queryByText('safe@company.com')).not.toBeInTheDocument();
  });

  it('does not add invalid email', async () => {
    const user = userEvent.setup();
    render(
      <GuardrailsModal
        open={true}
        onClose={onClose}
        onSave={onSave}
        currentConfig={{ ...ENABLED_CONFIG, whitelisted_emails: [] }}
      />
    );

    const input = screen.getByPlaceholderText('user@example.com');
    await user.type(input, 'notanemail{Enter}');

    await user.click(screen.getByText('Save'));
    const savedConfig = onSave.mock.calls[0][0] as PIIGuardConfig;
    expect(savedConfig.whitelisted_emails).toEqual([]);
  });

  it('does not add duplicate emails', async () => {
    const user = userEvent.setup();
    render(
      <GuardrailsModal
        open={true}
        onClose={onClose}
        onSave={onSave}
        currentConfig={ENABLED_CONFIG}
      />
    );

    const input = screen.getByPlaceholderText('user@example.com');
    await user.type(input, 'safe@company.com{Enter}');

    await user.click(screen.getByText('Save'));
    const savedConfig = onSave.mock.calls[0][0] as PIIGuardConfig;
    expect(savedConfig.whitelisted_emails).toEqual(['safe@company.com']);
  });

  it('holds images back only after the switch is turned on', async () => {
    const user = userEvent.setup();
    render(
      <GuardrailsModal open={true} onClose={onClose} onSave={onSave} currentConfig={ENABLED_CONFIG} />
    );

    const toggle = screen.getByRole('switch', { name: 'Hold back images' });
    expect(toggle).not.toBeChecked();
    expect(toggle).toHaveAccessibleDescription(/can't be checked for personal data/);
    expect(toggle).toHaveAccessibleDescription(/applies to the whole workflow/);
    expect(toggle).toHaveAccessibleDescription(/administrator can turn this on for everyone/);

    toggle.focus();
    await user.keyboard(' ');
    expect(toggle).toBeChecked();

    await user.click(screen.getByText('Save'));
    expect(onSave).toHaveBeenCalledWith({ ...ENABLED_CONFIG, hold_back_images: true });
  });

  it('cannot hold images back without input scanning', async () => {
    const user = userEvent.setup();
    render(
      <GuardrailsModal
        open={true}
        onClose={onClose}
        onSave={onSave}
        currentConfig={{ ...ENABLED_CONFIG, hold_back_images: true }}
      />
    );

    const toggle = screen.getByRole('switch', { name: 'Hold back images' });
    expect(toggle).toBeChecked();

    await user.click(screen.getByRole('switch', { name: 'Scan user input' }));
    expect(toggle).toBeDisabled();
    expect(toggle).not.toBeChecked();
    expect(screen.getByText(/Images can't be checked/)).toBeVisible();
  });
});
