import { expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import ConversationExportMenu from '../components/shared/ConversationExportMenu';
import apiClient from '../api/client';
import { useUIStore } from '../stores/uiStore';

it('shows the detail of the server when a conversation could not be exported', async () => {
  useUIStore.setState({ toasts: [] });
  apiClient.defaults.adapter = vi.fn().mockRejectedValue({
    message: 'Request failed with status code 500', response: { status: 500, data: { detail: 'The file storage is full.' } },
  });
  render(<ConversationExportMenu messages={[{ role: 'user', content: 'Hello' }]} />);
  await userEvent.click(screen.getByTitle('Export conversation'));
  await userEvent.click(screen.getByText('PDF'));
  await waitFor(() => {
    expect(useUIStore.getState().toasts).toMatchObject([{ message: 'The file storage is full.', type: 'error' }]);
  });
});
