import { render, screen, fireEvent } from '@testing-library/react';
import { describe, it, expect, vi } from 'vitest';
import SettingsSidebar, { MobileSettingsTabs, type SettingsSection } from '../SettingsSidebar';

function renderSidebar(overrides: Partial<{
  activeSection: SettingsSection;
  onSelect: (s: SettingsSection) => void;
  collapsed: boolean;
  onToggleCollapse: () => void;
}> = {}) {
  const props = {
    activeSection: 'profile' as SettingsSection,
    onSelect: vi.fn(),
    collapsed: false,
    onToggleCollapse: vi.fn(),
    ...overrides,
  };
  const result = render(<SettingsSidebar {...props} />);
  return { ...result, props };
}

describe('SettingsSidebar', () => {
  it('renders all four nav items with labels when expanded', () => {
    renderSidebar();
    expect(screen.getByText('Profile')).toBeInTheDocument();
    expect(screen.getByText('Connected Accounts')).toBeInTheDocument();
    expect(screen.getByText('Change Password')).toBeInTheDocument();
    expect(screen.getByText('Two-Factor Auth')).toBeInTheDocument();
  });

  it('renders the Settings header when expanded', () => {
    renderSidebar();
    expect(screen.getByText('Settings')).toBeInTheDocument();
  });

  it('calls onSelect with correct key when a nav item is clicked', () => {
    const { props } = renderSidebar();

    fireEvent.click(screen.getByText('Connected Accounts'));
    expect(props.onSelect).toHaveBeenCalledWith('accounts');

    fireEvent.click(screen.getByText('Change Password'));
    expect(props.onSelect).toHaveBeenCalledWith('password');

    fireEvent.click(screen.getByText('Two-Factor Auth'));
    expect(props.onSelect).toHaveBeenCalledWith('2fa');

    fireEvent.click(screen.getByText('Profile'));
    expect(props.onSelect).toHaveBeenCalledWith('profile');
  });

  it('hides labels when collapsed', () => {
    renderSidebar({ collapsed: true });
    expect(screen.queryByText('Profile')).not.toBeInTheDocument();
    expect(screen.queryByText('Connected Accounts')).not.toBeInTheDocument();
    expect(screen.queryByText('Change Password')).not.toBeInTheDocument();
    expect(screen.queryByText('Two-Factor Auth')).not.toBeInTheDocument();
    expect(screen.queryByText('Settings')).not.toBeInTheDocument();
  });

  it('still renders four clickable buttons when collapsed', () => {
    renderSidebar({ collapsed: true });
    const navButtons = screen.getAllByRole('button');
    // 4 nav items + 1 toggle button = 5
    expect(navButtons.length).toBe(5);
  });

  it('calls onToggleCollapse when toggle button is clicked', () => {
    const { props } = renderSidebar();
    const toggleButton = screen.getByLabelText('Collapse sidebar');
    fireEvent.click(toggleButton);
    expect(props.onToggleCollapse).toHaveBeenCalledTimes(1);
  });

  it('shows expand label when collapsed', () => {
    renderSidebar({ collapsed: true });
    expect(screen.getByLabelText('Expand sidebar')).toBeInTheDocument();
  });

  it('highlights the active section', () => {
    renderSidebar({ activeSection: 'password' });
    const passwordButton = screen.getByText('Change Password').closest('button');
    expect(passwordButton?.className).toContain('bg-spotify-gray');
    expect(passwordButton?.className).toContain('text-spotify-white');
  });

  it('does not highlight inactive sections', () => {
    renderSidebar({ activeSection: 'password' });
    const profileButton = screen.getByText('Profile').closest('button');
    expect(profileButton?.className).toContain('text-spotify-silver');
    expect(profileButton?.className).not.toContain('bg-spotify-gray text-spotify-white');
  });

  it('shows tooltip titles on nav items when collapsed', () => {
    renderSidebar({ collapsed: true });
    const buttons = screen.getAllByRole('button');
    const navButtons = buttons.filter((btn) => btn.getAttribute('title'));
    expect(navButtons).toHaveLength(4);
    expect(navButtons.map((b) => b.getAttribute('title'))).toEqual([
      'Profile',
      'Connected Accounts',
      'Change Password',
      'Two-Factor Auth',
    ]);
  });
});

it('has tabs on a phone that a thumb can hit, and says which one is open', () => {
  const onSelect = vi.fn();
  render(<MobileSettingsTabs activeSection="password" onSelect={onSelect} />);
  const tabs = screen.getAllByRole('button');
  for (const tab of tabs) expect(tab).toHaveClass('min-h-[44px]');
  expect(tabs.filter((tab) => tab.getAttribute('aria-current'))).toEqual([screen.getByRole('button', { name: 'Password' })]);
  fireEvent.click(screen.getByRole('button', { name: 'Accounts' }));
  expect(onSelect).toHaveBeenCalledWith('accounts');
});
