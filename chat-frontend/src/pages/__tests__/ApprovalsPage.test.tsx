import { render, screen, waitFor } from '@testing-library/react';
import { vi } from 'vitest';
import ApprovalsPage from '../ApprovalsPage';

vi.mock('../../api/approvals', () => ({
  fetchApprovalsCategorised: vi.fn().mockResolvedValue({
    to_give: [],
    to_receive: [],
    done: [],
  }),
  resolveApproval: vi.fn(),
}));

describe('ApprovalsPage', () => {
  it('renders the page title', async () => {
    render(<ApprovalsPage />);
    expect(screen.getByText('Approvals')).toBeInTheDocument();
  });

  it('renders all four category columns after loading', async () => {
    render(<ApprovalsPage />);
    await waitFor(() => {
      expect(screen.getAllByText('To Give').length).toBeGreaterThanOrEqual(1);
    });
    expect(screen.getAllByText('To Receive').length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText('Approved').length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText('Rejected').length).toBeGreaterThanOrEqual(1);
  });
});
