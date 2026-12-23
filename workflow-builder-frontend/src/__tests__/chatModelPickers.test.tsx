import type { ReactElement } from 'react';
import { beforeEach, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import AddChannelModal from '../components/modals/AddChannelModal';
import ExtractionConfigTab from '../components/rag/ExtractionConfigTab';
import LLMComparePage from '../pages/LLMComparePage';
import SettingsPage from '../pages/SettingsPage';
import apiClient from '../api/client';
import { useLLMStore } from '../stores/llmStore';
import { asRole } from './asRole';

const config = (name: string, type: string) => ({
  id: name, vendor_name: 'v', name, type, status: 'production', max_tokens: 1, temperature: 0, has_api_key: true,
});

beforeEach(() => {
  asRole('Admin');
  vi.restoreAllMocks();
  const configs = [config('pixels', 'image_generation'), config('clips', 'video'), config('vectors', 'embedding'), config('scans', 'ocr'),
    config('voices', 'audio'), config('judge', 'decision'), config('talker', 'read_only')];
  vi.spyOn(apiClient, 'get').mockImplementation(async (url) => ({ data: url === '/llm/configs' ? configs : url === '/settings' ? {} : [] }));
  useLLMStore.setState({ configs: [], loading: false, loaded: false, error: null });
});

const nothing = async () => {};
const PLACES: Record<string, ReactElement> = {
  'the settings': <SettingsPage />,
  'the comparison': <LLMComparePage />,
  'a channel': <AddChannelModal open onClose={vi.fn()} channelType="slack" />,
  'knowledge extraction': (
    <ExtractionConfigTab store={{ id: 's', config: null, documents: [], status: 'ready' } as never} onSave={nothing} onExtract={vi.fn()} onCancel={vi.fn()} saving={false} />
  ),
};

it.each(Object.entries(PLACES))('only chat models are offered as one in %s', async (place, page) => {
  render(<MemoryRouter>{page}</MemoryRouter>);
  await waitFor(() => expect(screen.getAllByRole('option', { name: /talker/ }).length).toBeGreaterThan(0));
  const pickers = screen.getAllByRole('combobox').filter((s) => within(s).queryByRole('option', { name: /talker/ }));
  const offered = pickers.flatMap((s) => within(s).getAllByRole('option')).map((o) => o.textContent ?? '');
  expect(offered.filter((o) => /pixels|clips|vectors|scans|voices/.test(o))).toEqual([]);
  // Only the settings have places for a decision model, where a chat model may stand in.
  expect(offered.some((o) => /judge/.test(o))).toBe(place === 'the settings');
});

it('keeps the saved models of a knowledge base that are not offered any more, until another is chosen', async () => {
  const onSave = vi.fn().mockResolvedValue(undefined);
  const config = { extraction_llm_model: 'v/scans', evaluator_llm_model: 'gone/model' };
  render(
    <MemoryRouter>
      <ExtractionConfigTab
        store={{ id: 's', config, documents: [], status: 'ready' } as never}
        onSave={onSave} onExtract={vi.fn()} onCancel={vi.fn()} saving={false}
      />
    </MemoryRouter>,
  );
  const extraction = screen.getByLabelText('Extraction Model');
  await waitFor(() => expect(within(extraction).getByRole('option', { name: /talker/ })).toBeInTheDocument());
  expect(extraction).toHaveValue('v/scans');
  expect(screen.getByLabelText('Evaluator Model')).toHaveValue('gone/model');

  await userEvent.click(screen.getByRole('button', { name: /^Save/ }));
  expect(onSave).toHaveBeenCalledWith(expect.objectContaining(config));

  await userEvent.selectOptions(extraction, 'v/talker');
  expect(within(extraction).queryByRole('option', { name: /scans/ })).not.toBeInTheDocument();
});
