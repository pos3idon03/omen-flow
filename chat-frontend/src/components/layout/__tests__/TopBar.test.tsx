import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import TopBar from '../TopBar';

function renderTopBar(route = '/') {
  return render(
    <MemoryRouter initialEntries={[route]}>
      <TopBar />
    </MemoryRouter>,
  );
}

describe('TopBar', () => {
  it('renders the OMEN brand text', () => {
    renderTopBar();
    expect(screen.getByText('OMEN')).toBeInTheDocument();
  });

  it('renders navigation links', () => {
    renderTopBar();
    expect(screen.getByText('Home')).toBeInTheDocument();
    expect(screen.getByText('Chat')).toBeInTheDocument();
    expect(screen.getByText('Approvals')).toBeInTheDocument();
  });

  it('renders the user menu button', () => {
    renderTopBar();
    expect(screen.getByLabelText('User menu')).toBeInTheDocument();
  });

  it('highlights the active nav link', () => {
    renderTopBar('/approvals');
    const approvalsLink = screen.getByText('Approvals').closest('a');
    expect(approvalsLink?.className).toContain('bg-spotify-green');
  });

  it('renders OMEN with display font', () => {
    renderTopBar();
    const brandEl = screen.getByText('OMEN');
    expect(brandEl.className).toContain('font-display');
  });
});
