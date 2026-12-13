import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import JobPositionEditorPage from '../pages/JobPositionEditorPage';
import JobPositionsPage from '../pages/JobPositionsPage';
import LLMVendorsPage from '../pages/LLMVendorsPage';
import OfficePage from '../pages/OfficePage';
import RAGDetailPage from '../pages/RAGDetailPage';
import TemplateUploadModal from '../components/modals/TemplateUploadModal';
import apiClient from '../api/client';
import { useUIStore } from '../stores/uiStore';
import { asRole } from './asRole';

vi.mock('pixi.js', () => ({
  Application: class { canvas = document.createElement('canvas'); init = () => new Promise(() => {}); destroy = () => {}; },
}));
vi.mock('../game/OfficeRenderer', () => ({ default: () => null }));

const TAKEN = 'This already exists, so it was not saved. Please choose another name, or change the one that exists.';
const BAD_CONFIG = 'The configuration of the knowledge base is not valid.';
const refused = (status: number, text: string) => Object.assign(new Error(text), { status });
const POSITION = { id: 'j', name: 'Clerk', description: '', icon: null, icon_color: null, department_id: null, workflows: [], agents: [], created_at: null };
const VENDOR = { id: 'v', vendor_name: 'openai', model_name: 'gpt-4o', input_cost_per_million_tokens: 1, output_cost_per_million_tokens: 2 };
const FINANCE = { id: 'dep', name: 'Finance', description: '', color: '#4A90D9', icon: '' };
const STORE = {
  id: 'k', name: 'Manuals', description: '', mode: 'graph', status: 'ready', document_count: 1, triple_count: 0,
  config: { chunking: { strategy: 'fixed', chunk_size: 700, chunk_overlap: 70, semantic_threshold: 0.8 } },
  documents: [{ id: 'd', filename: 'guide.pdf', file_size: 1, chunk_count: 0, status: 'uploaded' }],
};
const ANSWERS: Record<string, unknown> = {
  '/job-positions': { job_positions: [], total: 0 }, '/job-positions/j': POSITION, '/llm/vendors': [VENDOR], '/rag/k': STORE,
  '/departments': { departments: [FINANCE], total: 1 }, '/office/job-positions': { job_positions: [], total: 0 },
  '/workflows': [], '/agents': { agents: [], total: 0 }, '/llm/configs': [],
};

const post = vi.spyOn(apiClient, 'post');
const put = vi.spyOn(apiClient, 'put');

beforeEach(() => {
  asRole('Builder');
  vi.stubGlobal('EventSource', class { close() {} });
  vi.spyOn(apiClient, 'get').mockImplementation((url) =>
    url in ANSWERS ? Promise.resolve({ data: ANSWERS[url] }) : Promise.reject(new Error('offline')));
  post.mockReset().mockRejectedValue(refused(409, TAKEN));
  put.mockReset().mockRejectedValue(refused(409, TAKEN));
  useUIStore.setState({ toasts: [] });
});

const at = (path: string, route: string, page: JSX.Element) => render(
  <MemoryRouter initialEntries={[path]}><Routes><Route path={route} element={page} /></Routes></MemoryRouter>,
);
const press = async (name: string) => userEvent.click((await screen.findAllByRole('button', { name }))[0]);
/** It is at the form, not only in a message that goes away. */
async function showsAtForm(text: string) {
  expect(await screen.findByRole('alert')).toHaveTextContent(text);
  expect(useUIStore.getState().toasts).toEqual([]);
}

describe('a name that is taken is told at its form, which stays open', () => {
  it('for a new vendor, and not when the form is opened again', async () => {
    at('/v', '/v', <LLMVendorsPage />);
    await press('New Vendor');
    await userEvent.selectOptions(screen.getByLabelText('Vendor'), 'openai');
    await userEvent.type(screen.getByLabelText('Model'), 'gpt-4o');
    await userEvent.type(screen.getByLabelText('Input Cost / 1M Tokens'), '1');
    await userEvent.type(screen.getByLabelText('Output Cost / 1M Tokens'), '2');
    await press('Create');
    await showsAtForm(TAKEN);
    expect(screen.getByLabelText('Model')).toHaveValue('gpt-4o');
    await press('Cancel');
    await press('New Vendor');
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('for a new job position, and not when the form is opened again', async () => {
    at('/j', '/j', <JobPositionsPage />);
    await press('Create Job Position');
    await userEvent.type(screen.getByLabelText('Name'), 'Clerk');
    await press('Create');
    await showsAtForm(TAKEN);
    expect(screen.getByLabelText('Name')).toHaveValue('Clerk');
    await press('Cancel');
    await press('Create Job Position');
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('for a job position that is changed, until the next try', async () => {
    at('/j/j', '/j/:id', <JobPositionEditorPage />);
    await userEvent.type(await screen.findByLabelText('Name'), ' 2');
    await press('Save');
    await showsAtForm(TAKEN);
    put.mockResolvedValueOnce({ data: POSITION });
    await press('Save');
    await waitFor(() => expect(screen.queryByRole('alert')).not.toBeInTheDocument());
  });

  it.each([['new', 'Add', 'Create'], ['changed', 'Edit Finance', 'Update']])('for a %s department', async (_kind, open, save) => {
    at('/o', '/o', <OfficePage />);
    await screen.findByText('Finance');
    await press(open);
    const name = screen.getByPlaceholderText('Department name');
    await userEvent.clear(name);
    await userEvent.type(name, 'Sales');
    await press(save);
    await showsAtForm(TAKEN);
    expect(name).toHaveValue('Sales');
  });
});

it('says when a department could not be deleted', async () => {
  vi.spyOn(apiClient, 'delete').mockRejectedValue(refused(500, 'It is in use.'));
  at('/o', '/o', <OfficePage />);
  await press('Delete Finance');
  await waitFor(() => expect(useUIStore.getState().toasts.map((t) => t.message)).toEqual(['It is in use.']));
  expect(screen.getByText('Finance')).toBeInTheDocument();
});

it('says at the form why a template was not taken', async () => {
  const onClose = vi.fn();
  render(<TemplateUploadModal open onClose={onClose} onUpload={() => Promise.reject(refused(400, 'This type is not allowed.'))} />);
  await userEvent.type(screen.getByLabelText('Template Name'), 'Deck');
  await userEvent.upload(document.querySelector<HTMLInputElement>('input[type=file]')!, new File(['x'], 'deck.pdf'));
  await press('Upload');
  await showsAtForm('This type is not allowed.');
  expect(onClose).not.toHaveBeenCalled();
});

describe('the sizes of a knowledge base', () => {
  const open = async () => {
    at('/rag/k', '/rag/:id', <RAGDetailPage />);
    await press('Extraction & Chunking');
  };
  /** As a paste or the arrows of the field do it. */
  const type = (label: RegExp, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } });

  it.each([
    [/Chunk Size/, '0', 'The chunk size must be a whole number of at least 1.'],
    [/Chunk Size/, '-5', 'The chunk size must be a whole number of at least 1.'],
    [/Chunk Size/, '2.5', 'The chunk size must be a whole number of at least 1.'],
    [/Overlap/, '-1', 'The overlap must be a whole number of at least 0.'],
  ])('%s of %s is told at its field, and nothing is sent', async (label, value, sentence) => {
    await open();
    type(label, value);
    await press('Save Configuration');
    await showsAtForm(sentence);
    expect(screen.getByLabelText(label)).toHaveAccessibleDescription(sentence);
    expect(screen.getByLabelText(label)).toBeInvalid();
    expect(screen.getByLabelText(label)).toHaveFocus();
    await press('Run Extraction');
    expect(put).not.toHaveBeenCalled();
    expect(post).not.toHaveBeenCalled();

    type(label, '10');
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('a size is not called wrong before its field is left', async () => {
    await open();
    type(/Chunk Size/, '0');
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    fireEvent.blur(screen.getByLabelText(/Chunk Size/));
    expect(screen.getByRole('alert')).toHaveTextContent('at least 1');
  });

  it('an impossible overlap stays in sight when another strategy hides its field', async () => {
    await open();
    type(/Overlap/, '-1');
    await userEvent.selectOptions(screen.getByLabelText(/Strategy/), 'semantic');
    await press('Save Configuration');
    await showsAtForm('The overlap must be a whole number of at least 0.');
  });

  it('a configuration that the server refuses is told at the form, and no extraction begins with the old one', async () => {
    put.mockRejectedValue(refused(422, BAD_CONFIG));
    await open();
    await press('Run Extraction');
    await showsAtForm(BAD_CONFIG);
    expect(put).toHaveBeenCalledTimes(1);
    expect(post).not.toHaveBeenCalled();
  });

  it('a possible one is saved and the extraction begins', async () => {
    put.mockResolvedValue({ data: STORE });
    post.mockResolvedValue({ data: {} });
    await open();
    await press('Run Extraction');
    await waitFor(() => expect(post).toHaveBeenCalledWith('/rag/k/extract'));
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });
});
