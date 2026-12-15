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

beforeEach(() => {
  useToolStore.setState({ tools: [], fetchTools: vi.fn() });
  usePromptStore.setState({ prompts: [], fetchPrompts: vi.fn() });
  useDepartmentStore.setState({ departments: [], fetchDepartments: vi.fn() });
  useTemplateStore.setState({ templates: [], fetchTemplates: vi.fn() });
  useRAGStore.setState({ stores: [], allStores: [], fetchStores: vi.fn(), fetchAllStores: vi.fn() });
});

describe('the PDF mode of an agent', () => {
  const open = async (config: Record<string, unknown>) => {
    render(<AgentConfigTabs {...DEFAULT_PROPS} config={config} />);
    await userEvent.click(screen.getByText('Config'));
    return screen.getByLabelText('PDF Processing') as HTMLSelectElement;
  };

  it('offers Automatic first, and stays PaddleOCR until it is chosen', async () => {
    const select = await open({});
    expect(select.options[0]).toHaveTextContent('Automatic');
    expect(select).toHaveDisplayValue('PaddleOCR');
    await userEvent.selectOptions(select, 'Automatic');
    expect(DEFAULT_PROPS.onConfigChange).toHaveBeenCalledWith(expect.objectContaining({ pdf_ocr_mode: 'auto' }));
  });

  it('explains Automatic', async () => {
    expect(await open({ pdf_ocr_mode: 'auto' })).toHaveDisplayValue('Automatic');
    expect(screen.getByText(/reads the text of the file directly.*vision model only for scanned pages/i)).toBeInTheDocument();
  });
});
