import { render, screen, fireEvent } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import UserMenu from '../UserMenu';

function renderUserMenu() {
  return render(
    <MemoryRouter>
      <UserMenu />
    </MemoryRouter>,
  );
}

describe('UserMenu', () => {
  it('renders the user icon button', () => {
    renderUserMenu();
    expect(screen.getByLabelText('User menu')).toBeInTheDocument();
  });

  it('does not show dropdown by default', () => {
    renderUserMenu();
    expect(screen.queryByText('Settings')).not.toBeInTheDocument();
    expect(screen.queryByText('Logout')).not.toBeInTheDocument();
  });

  it('shows dropdown when clicked', () => {
    renderUserMenu();
    fireEvent.click(screen.getByLabelText('User menu'));
    expect(screen.getByText('Settings')).toBeInTheDocument();
    expect(screen.getByText('Logout')).toBeInTheDocument();
  });

  it('hides dropdown when clicked again', () => {
    renderUserMenu();
    const button = screen.getByLabelText('User menu');
    fireEvent.click(button);
    expect(screen.getByText('Settings')).toBeInTheDocument();
    fireEvent.click(button);
    expect(screen.queryByText('Settings')).not.toBeInTheDocument();
  });

  it('closes dropdown on outside click', () => {
    renderUserMenu();
    fireEvent.click(screen.getByLabelText('User menu'));
    expect(screen.getByText('Settings')).toBeInTheDocument();
    fireEvent.mouseDown(document.body);
    expect(screen.queryByText('Settings')).not.toBeInTheDocument();
  });
});
