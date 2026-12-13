import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import JobPositionEditorPage from '../pages/JobPositionEditorPage';
import JobPositionsPage from '../pages/JobPositionsPage';
import LLMVendorsPage from '../pages/LLMVendorsPage';
import OfficePage from '../pages/OfficePage';
import RAGDetailPage from '../pages/RAGDetailPage';
import RAGPage from '../pages/RAGPage';
import SettingsPage from '../pages/SettingsPage';
import ToolInstructionsPage from '../pages/ToolInstructionsPage';
import ToolsPage from '../pages/ToolsPage';
import WorkflowRunDetailPage from '../pages/WorkflowRunDetailPage';
import apiClient from '../api/client';
import { asRole } from './asRole';

vi.mock('pixi.js', () => ({
  Application: class { canvas = document.createElement('canvas'); init = () => new Promise(() => {}); destroy = () => {}; },
}));
vi.mock('../game/OfficeRenderer', () => ({ default: () => null }));

const CONFIG = {
  chunking: { strategy: 'fixed', chunk_size: 700, chunk_overlap: 70, semantic_threshold: 0.8 },
  ontology: { entity_types: ['Protein'], relationship_types: ['BINDS'], custom_schema: {} },
};
const STORE = {
  id: 'k', name: 'Manuals', description: '', mode: 'graph', status: 'ready', document_count: 1, triple_count: 3, created_at: null,
  updated_at: null, config: CONFIG, neo4j_database: null, error_message: null,
  documents: [{ id: 'd', filename: 'guide.pdf', file_size: 2048, chunk_count: 2, status: 'indexed' }],
};
const POSITION = {
  id: 'j', name: 'Clerk', description: 'Answers letters', icon: 'Briefcase', icon_color: 'bg-slate-500', department_id: 'dep',
  department_name: 'Finance', workflows: [{ id: 'w', name: 'Post', description: '' }], agents: [{ id: 'a', name: 'Helper', description: '' }],
  created_at: '2026-01-01T00:00:00Z',
};
const QUESTION = {
  id: 'q', question: 'What is it?', expected_answer: 'A guide', status: 'pending', is_synthetic: false, relevant_chunk_ids: [],
};
const TEMPLATE = { id: 't', name: 'Report 1', category: 'report', description: '', tags: [], file_type: 'pdf', file_size: 10, is_default: false };
const TOOL = {
  id: 'm', name: 'mine', description: '', instructions: 'Ask politely', source_tool: 'mine', url: 'http://x/mcp', transport: 'http',
  has_api_key: false, tool_type: 'mcp', is_builtin: false, auth_method: 'none',
};
const VENDOR = { id: 'v', vendor_name: 'openai', model_name: 'gpt-4o', input_cost_per_million_tokens: 1, output_cost_per_million_tokens: 2 };
const MODEL = { id: 'c', vendor_name: 'openai', name: 'gpt-4o', type: 'read_only', status: 'production' };

let answers: Record<string, unknown>;
let asked: string[];
/** Every request that changes something. */
let sent: string[];

beforeEach(() => {
  vi.restoreAllMocks();
  vi.stubGlobal('ResizeObserver', class { observe() {} unobserve() {} disconnect() {} });
  vi.stubGlobal('EventSource', class { close() {} });
  asked = [];
  sent = [];
  answers = {
    '/rag': [STORE], '/rag/k': STORE, '/rag/k/ground-truth': [QUESTION], '/rag/k/evaluate/latest': null,
    '/rag/k/evaluate/history': [{ id: 'run', run_label: 'Friday', is_baseline: false, summary: {} }],
    '/rag/k/graph-sample': { nodes: [], links: [] },
    '/job-positions': { job_positions: [POSITION], total: 1 }, '/job-positions/j': POSITION,
    '/office/job-positions': { job_positions: [], total: 0 },
    '/departments': { departments: [{ id: 'dep', name: 'Finance', description: '', color: '#4A90D9', icon: '' }], total: 1 },
    '/workflows': [{ id: 'w', name: 'Post', description: '' }], '/agents': { agents: [{ id: 'a', name: 'Helper', description: '' }], total: 1 },
    '/llm/vendors': [VENDOR], '/llm/configs': [MODEL],
    '/settings': { primary_llm_config_id: 'c', soul_north_star: 'Be kind' },
    '/templates': [TEMPLATE], '/tools': { tools: [TOOL] },
  };
  vi.spyOn(apiClient, 'get').mockImplementation((url) => {
    asked.push(url);
    const path = url.replace(/\?$/, '');
    return path in answers ? Promise.resolve({ data: structuredClone(answers[path]) }) : Promise.reject(new Error(`offline ${path}`));
  });
  for (const method of ['post', 'put', 'patch', 'delete'] as const) {
    vi.spyOn(apiClient, method).mockImplementation((url: string) => {
      sent.push(`${method} ${url}`);
      return Promise.reject(new Error('refused'));
    });
  }
});

const at = (path: string, route: string, page: JSX.Element) => render(
  <MemoryRouter initialEntries={[path]}><Routes><Route path={route} element={page} /></Routes></MemoryRouter>,
);
const openTab = async (name: string) => userEvent.click(await screen.findByRole('button', { name }));
function offers(can: boolean, names: (string | RegExp)[]) {
  for (const name of names) expect(screen.queryAllByRole('button', { name }).length > 0, String(name)).toBe(can);
}
const saysWhoMayChange = (can: boolean) =>
  expect(screen.queryAllByText('Changes can only be saved with the Builder role.').length > 0).toBe(!can);

describe.each([['Builder', true], ['Viewer', false], [null, false]])('the role %s (may change: %s)', (role, can) => {
  beforeEach(() => asRole(role));

  it('makes and deletes job positions, or only opens them', async () => {
    at('/job-positions', '/job-positions', <JobPositionsPage />);
    expect(await screen.findByRole('button', { name: 'Open Clerk' })).toBeInTheDocument();
    offers(can, ['Create Job Position', 'Delete Clerk']);
  });

  it('changes a job position, or only reads it', async () => {
    at('/job-positions/j', '/job-positions/:id', <JobPositionEditorPage />);
    const name = await screen.findByLabelText('Name');
    expect(name).toHaveValue('Clerk');
    expect(name.hasAttribute('readonly')).toBe(!can);
    expect(screen.getByLabelText('Description').hasAttribute('readonly')).toBe(!can);
    expect(screen.getByRole('combobox', { name: 'Department' }).hasAttribute('disabled')).toBe(!can);
    expect(await screen.findByRole('option', { name: 'Finance', selected: true })).toBeInTheDocument();
    offers(can, ['Save']);
    saysWhoMayChange(can);

    await openTab('Workflows');
    expect(await screen.findByText('Post')).toBeInTheDocument();
    offers(can, ['Remove Post', 'Save Workflows']);
    expect(!!screen.queryByRole('combobox', { name: 'Add a workflow' })).toBe(can);
    saysWhoMayChange(can);

    await openTab('Agents');
    expect(await screen.findByText('Helper')).toBeInTheDocument();
    offers(can, ['Remove Helper', 'Save Agents']);
    expect(!!screen.queryByRole('combobox', { name: 'Add an agent' })).toBe(can);
    saysWhoMayChange(can);
  });

  it('changes vendors, or only reads them', async () => {
    at('/llm-vendors', '/llm-vendors', <LLMVendorsPage />);
    expect(await screen.findByText('gpt-4o')).toBeInTheDocument();
    offers(can, ['New Vendor', 'Edit openai gpt-4o', 'Delete openai gpt-4o']);
    expect(!!screen.queryByRole('columnheader', { name: 'Actions' })).toBe(can);
  });

  it('makes and deletes knowledge bases, or only opens them', async () => {
    at('/rag', '/rag', <RAGPage />);
    expect(await screen.findByRole('button', { name: 'Open Manuals' })).toBeInTheDocument();
    offers(can, ['New Knowledge Graph', 'Delete Manuals']);
  });

  it('changes the documents and settings of a knowledge base, or only reads them', async () => {
    at('/rag/k', '/rag/:id', <RAGDetailPage />);
    expect(await screen.findByText('guide.pdf')).toBeInTheDocument();
    offers(can, ['Delete guide.pdf']);
    expect(!!screen.queryByText(/Drop files here/)).toBe(can);

    await openTab('Extraction & Chunking');
    const size = screen.getByLabelText(/Chunk Size/);
    expect(size).toHaveValue(700);
    expect(size.matches(':disabled')).toBe(!can);
    expect(screen.getByText('Protein')).toBeInTheDocument();
    offers(can, ['Remove Protein', 'Remove BINDS', 'Save Configuration', 'Run Extraction']);
    expect(!!screen.queryByPlaceholderText(/Add entity type/)).toBe(can);
    expect(!!screen.queryByPlaceholderText(/Add relationship type/)).toBe(can);
    saysWhoMayChange(can);
  });

  it('evaluates a knowledge base, or only reads the questions and the history', async () => {
    at('/rag/k', '/rag/:id', <RAGDetailPage />);
    await openTab('Evaluation & QA');
    const question = await screen.findByDisplayValue('What is it?');
    expect(question.hasAttribute('readonly')).toBe(!can);
    offers(can, ['Generate', 'Run Evaluation', 'Add question', 'Approve question', 'Reject question', 'Delete question']);
    saysWhoMayChange(can);

    fireEvent.focus(question);
    fireEvent.blur(question);
    fireEvent.blur(screen.getByDisplayValue('A guide'));
    expect(sent.length > 0).toBe(can);

    await openTab('History');
    expect(await screen.findByText('Friday')).toBeInTheDocument();
    offers(can, ['Baseline']);
  });

  it('stops an extraction, or only watches it, and may always ask questions', async () => {
    answers['/rag/k'] = { ...STORE, status: 'processing' };
    at('/rag/k', '/rag/:id', <RAGDetailPage />);
    await openTab('Graph Visualization');
    expect(screen.getByText('Graph extraction is in progress...')).toBeInTheDocument();
    offers(can, ['Stop']);
    await openTab('Extraction & Chunking');
    offers(can, ['Stop Extraction']);
    await openTab('Query Playground');
    expect(screen.getByText(/Ask a question to test/)).toBeInTheDocument();
  });

  it('changes the settings and templates, or only reads them', async () => {
    at('/settings', '/settings', <SettingsPage />);
    expect(await screen.findByDisplayValue('Be kind')).toBeInTheDocument();
    expect(screen.getByDisplayValue('Be kind').hasAttribute('readonly')).toBe(!can);
    expect(screen.getByLabelText('Primary LLM').matches(':disabled')).toBe(!can);
    expect(screen.getByLabelText('Primary LLM')).toHaveValue('c');
    expect(screen.getByLabelText('Primary OCR LLM').matches(':disabled')).toBe(!can);
    expect(await screen.findByText('Report 1')).toBeInTheDocument();
    offers(can, ['Test', 'Save LLM Preferences', 'Save SOUL Description', 'Upload Template', 'Delete Report 1']);
    expect(screen.getByRole('button', { name: /Change Password/ })).toBeInTheDocument();
    saysWhoMayChange(can);
  });

  it('changes departments, or only reads them', async () => {
    at('/office', '/office', <OfficePage />);
    expect(await screen.findByText('Finance')).toBeInTheDocument();
    offers(can, ['Add', 'Edit Finance', 'Delete Finance']);
  });

  it('asks an MCP server for its tools, or only reads the instructions', async () => {
    at('/tools/m/instructions', '/tools/:id/instructions', <ToolInstructionsPage />);
    const text = await screen.findByDisplayValue('Ask politely');
    expect(text.hasAttribute('readonly')).toBe(!can);
    offers(can, ['List Tools', 'Prettify Skill', 'Update Instructions']);
    expect(!!screen.queryByText(/Click "List Tools"/)).toBe(can);
    saysWhoMayChange(can);
  });

  it('opens the memories of tools and workflows, or is not offered them', async () => {
    const { unmount } = at('/tools', '/tools', <ToolsPage />);
    expect(await screen.findByRole('button', { name: 'Version history' })).toBeInTheDocument();
    offers(can, ['Tool memories']);
    unmount();
    at('/observability/workflows/w', '/observability/workflows/:workflowId', <WorkflowRunDetailPage />);
    offers(can, ['Memories']);
    expect(asked.some((url) => url.endsWith('/memories'))).toBe(false);
  });

  it('is told what an empty page waits for', async () => {
    answers['/job-positions'] = { job_positions: [], total: 0 };
    answers['/llm/vendors'] = [];
    answers['/rag'] = [];
    answers['/templates'] = [];
    answers['/departments'] = { departments: [], total: 0 };
    const pages: [string, JSX.Element, RegExp, RegExp, string][] = [
      ['/job-positions', <JobPositionsPage />, /No job positions yet/, /Create your first/, 'Create Job Position'],
      ['/llm-vendors', <LLMVendorsPage />, /No LLM vendors configured yet/, /$^/, 'Add Vendor'],
      ['/rag', <RAGPage />, /No knowledge bases yet/, /Create your first/, 'Create Knowledge Graph'],
      ['/settings', <SettingsPage />, /No templates uploaded yet/, /Click "Upload Template"/, 'Upload Template'],
      ['/office', <OfficePage />, /No departments yet/, /Create one/, 'Add'],
    ];
    for (const [path, page, empty, invitation, button] of pages) {
      const { unmount } = at(path, path, page);
      const text = await screen.findByText(empty);
      if (invitation.source !== '$^') expect(invitation.test(text.textContent!), path).toBe(can);
      offers(can, [button]);
      unmount();
    }
  });
});
