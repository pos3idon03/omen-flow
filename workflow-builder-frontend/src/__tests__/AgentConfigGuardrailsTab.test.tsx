import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import AgentConfigTabs from '../components/agents/AgentConfigTabs';
import { useToolStore } from '../stores/toolStore';
import { usePromptStore } from '../stores/promptStore';
import { useDepartmentStore } from '../stores/departmentStore';
import { useTemplateStore } from '../stores/templateStore';
import { useRAGStore } from '../stores/ragStore';

vi.mock('../api/agents');
vi.mock('../api/rag');

const DEFAULT_PROPS = {
  name: 'Test Agent',
  description: 'A test agent',
  config: {} as Record<string, unknown>,
  departmentId: '',
  onNameChange: vi.fn(),
  onDescriptionChange: vi.fn(),
  onConfigChange: vi.fn(),
  onDepartmentChange: vi.fn(),
  onSave: vi.fn(),
  saving: false,
};

describe('AgentConfigTabs – Guardrails tab', () => {
  beforeEach(() => {
    useToolStore.setState({ tools: [], fetchTools: vi.fn() });
    usePromptStore.setState({ prompts: [], fetchPrompts: vi.fn() });
    useDepartmentStore.setState({ departments: [], fetchDepartments: vi.fn() });
    useTemplateStore.setState({ templates: [], fetchTemplates: vi.fn() });
    useRAGStore.setState({ stores: [], allStores: [], fetchStores: vi.fn(), fetchAllStores: vi.fn() });
    vi.clearAllMocks();
  });

  it('renders the Guardrails tab button', () => {
    render(<AgentConfigTabs {...DEFAULT_PROPS} />);
    expect(screen.getByText('Guardrails')).toBeInTheDocument();
  });

  it('shows PII guardrails header when the Guardrails tab is clicked', async () => {
    const user = userEvent.setup();
    render(<AgentConfigTabs {...DEFAULT_PROPS} />);

    await user.click(screen.getByText('Guardrails'));

    expect(screen.getByText('PII Guardrails')).toBeInTheDocument();
    expect(screen.getByText('Enable PII guardrails')).toBeInTheDocument();
  });

  it('does not show strategy or PII types when guardrails are disabled', async () => {
    const user = userEvent.setup();
    render(
      <AgentConfigTabs
        {...DEFAULT_PROPS}
        config={{
          pii_guard_config: {
            enabled: false,
            strategy: 'redact',
            pii_types: ['email', 'credit_card', 'phone', 'ssn', 'ip', 'api_key'],
            apply_to_input: true,
            apply_to_output: false,
            whitelisted_emails: [],
          },
        }}
      />,
    );

    await user.click(screen.getByText('Guardrails'));

    expect(screen.queryByText('Strategy')).not.toBeInTheDocument();
    expect(screen.queryByText('PII types to detect')).not.toBeInTheDocument();
    expect(screen.queryByText('Scan direction')).not.toBeInTheDocument();
  });

  it('shows full config when guardrails are enabled via config prop', async () => {
    const user = userEvent.setup();
    render(
      <AgentConfigTabs
        {...DEFAULT_PROPS}
        config={{
          pii_guard_config: {
            enabled: true,
            strategy: 'redact',
            pii_types: ['email', 'phone'],
            apply_to_input: true,
            apply_to_output: false,
            whitelisted_emails: [],
          },
        }}
      />,
    );

    await user.click(screen.getByText('Guardrails'));

    expect(screen.getByText('Strategy')).toBeInTheDocument();
    expect(screen.getByText('PII types to detect')).toBeInTheDocument();
    expect(screen.getByText('Scan direction')).toBeInTheDocument();
    expect(screen.getByText('Whitelisted emails')).toBeInTheDocument();
  });

  it('calls onConfigChange when the enable toggle is clicked', async () => {
    const onConfigChange = vi.fn();
    const user = userEvent.setup();
    render(<AgentConfigTabs {...DEFAULT_PROPS} onConfigChange={onConfigChange} />);

    await user.click(screen.getByText('Guardrails'));

    const enableLabel = screen.getByText('Enable PII guardrails').closest('label')!;
    const toggle = enableLabel.querySelector('[role="switch"]')!;
    await user.click(toggle);

    expect(onConfigChange).toHaveBeenCalledWith(
      expect.objectContaining({
        pii_guard_config: expect.objectContaining({ enabled: false }),
      }),
    );
  });

  it('calls onConfigChange with updated strategy', async () => {
    const onConfigChange = vi.fn();
    const user = userEvent.setup();
    render(
      <AgentConfigTabs
        {...DEFAULT_PROPS}
        onConfigChange={onConfigChange}
        config={{
          pii_guard_config: {
            enabled: true,
            strategy: 'redact',
            pii_types: ['email'],
            apply_to_input: true,
            apply_to_output: false,
            whitelisted_emails: [],
          },
        }}
      />,
    );

    await user.click(screen.getByText('Guardrails'));

    const select = screen.getByLabelText('Strategy');
    await user.selectOptions(select, 'block');

    expect(onConfigChange).toHaveBeenCalledWith(
      expect.objectContaining({
        pii_guard_config: expect.objectContaining({ strategy: 'block' }),
      }),
    );
  });

  it('toggles a PII type on/off', async () => {
    const onConfigChange = vi.fn();
    const user = userEvent.setup();
    render(
      <AgentConfigTabs
        {...DEFAULT_PROPS}
        onConfigChange={onConfigChange}
        config={{
          pii_guard_config: {
            enabled: true,
            strategy: 'redact',
            pii_types: ['email', 'phone'],
            apply_to_input: true,
            apply_to_output: false,
            whitelisted_emails: [],
          },
        }}
      />,
    );

    await user.click(screen.getByText('Guardrails'));

    const emailToggle = screen.getByText('Email addresses').closest('label')!.querySelector('[role="switch"]')!;
    await user.click(emailToggle);

    expect(onConfigChange).toHaveBeenCalledWith(
      expect.objectContaining({
        pii_guard_config: expect.objectContaining({
          pii_types: ['phone'],
        }),
      }),
    );
  });

  it('adds a whitelisted email', async () => {
    const onConfigChange = vi.fn();
    const user = userEvent.setup();
    render(
      <AgentConfigTabs
        {...DEFAULT_PROPS}
        onConfigChange={onConfigChange}
        config={{
          pii_guard_config: {
            enabled: true,
            strategy: 'redact',
            pii_types: ['email'],
            apply_to_input: true,
            apply_to_output: false,
            whitelisted_emails: [],
          },
        }}
      />,
    );

    await user.click(screen.getByText('Guardrails'));

    const input = screen.getByPlaceholderText('user@example.com');
    await user.type(input, 'test@example.com');
    await user.click(screen.getByText('Add'));

    expect(onConfigChange).toHaveBeenCalledWith(
      expect.objectContaining({
        pii_guard_config: expect.objectContaining({
          whitelisted_emails: ['test@example.com'],
        }),
      }),
    );
  });

  it('removes a whitelisted email', async () => {
    const onConfigChange = vi.fn();
    const user = userEvent.setup();
    render(
      <AgentConfigTabs
        {...DEFAULT_PROPS}
        onConfigChange={onConfigChange}
        config={{
          pii_guard_config: {
            enabled: true,
            strategy: 'redact',
            pii_types: ['email'],
            apply_to_input: true,
            apply_to_output: false,
            whitelisted_emails: ['keep@example.com', 'remove@example.com'],
          },
        }}
      />,
    );

    await user.click(screen.getByText('Guardrails'));

    expect(screen.getByText('keep@example.com')).toBeInTheDocument();
    expect(screen.getByText('remove@example.com')).toBeInTheDocument();

    const removeBtn = screen.getByText('remove@example.com').closest('span')!.querySelector('button')!;
    await user.click(removeBtn);

    expect(onConfigChange).toHaveBeenCalledWith(
      expect.objectContaining({
        pii_guard_config: expect.objectContaining({
          whitelisted_emails: ['keep@example.com'],
        }),
      }),
    );
  });

  it('toggles scan direction options', async () => {
    const onConfigChange = vi.fn();
    const user = userEvent.setup();
    render(
      <AgentConfigTabs
        {...DEFAULT_PROPS}
        onConfigChange={onConfigChange}
        config={{
          pii_guard_config: {
            enabled: true,
            strategy: 'redact',
            pii_types: ['email'],
            apply_to_input: true,
            apply_to_output: false,
            whitelisted_emails: [],
          },
        }}
      />,
    );

    await user.click(screen.getByText('Guardrails'));

    const outputToggle = screen.getByText('Scan LLM output').closest('label')!.querySelector('[role="switch"]')!;
    await user.click(outputToggle);

    expect(onConfigChange).toHaveBeenCalledWith(
      expect.objectContaining({
        pii_guard_config: expect.objectContaining({
          apply_to_output: true,
        }),
      }),
    );
  });

  const SAVED_CONFIG = {
    enabled: true,
    strategy: 'redact',
    pii_types: ['email'],
    apply_to_input: true,
    apply_to_output: false,
    whitelisted_emails: [],
  };

  it('holds images back only after the switch is turned on', async () => {
    const onConfigChange = vi.fn();
    const user = userEvent.setup();
    render(
      <AgentConfigTabs
        {...DEFAULT_PROPS}
        onConfigChange={onConfigChange}
        config={{ pii_guard_config: SAVED_CONFIG }}
      />,
    );

    await user.click(screen.getByText('Guardrails'));

    const toggle = screen.getByRole('switch', { name: 'Hold back images' });
    expect(toggle).not.toBeChecked();
    expect(toggle).toHaveAccessibleDescription(/can't be checked for personal data/);
    expect(toggle).toHaveAccessibleDescription(/models that make images or videos/);
    expect(toggle).toHaveAccessibleDescription(/applies to the whole workflow/);
    expect(toggle).toHaveAccessibleDescription(/administrator can turn this on for everyone/);
    await user.click(toggle);

    expect(onConfigChange).toHaveBeenCalledWith({
      pii_guard_config: { ...SAVED_CONFIG, hold_back_images: true },
    });
  });

  it('cannot hold images back without input scanning', async () => {
    const user = userEvent.setup();
    render(
      <AgentConfigTabs
        {...DEFAULT_PROPS}
        config={{ pii_guard_config: { ...SAVED_CONFIG, apply_to_input: false, hold_back_images: true } }}
      />,
    );

    await user.click(screen.getByText('Guardrails'));

    const toggle = screen.getByRole('switch', { name: 'Hold back images' });
    expect(toggle).toBeDisabled();
    expect(toggle).not.toBeChecked();
    expect(screen.getByText(/Images can't be checked/)).toBeVisible();
  });
});
