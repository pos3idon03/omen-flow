import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import PlatformRolesTab from '../components/roles/PlatformRolesTab';
import { listUsersWithRoles, updatePlatformRole } from '../api/authAdmin';
import { asRole } from './asRole';

vi.mock('../api/authAdmin', () => ({ listUsersWithRoles: vi.fn(), updatePlatformRole: vi.fn() }));
vi.mock('../api/operationalRoles', () => ({ removeUserFromAllRoles: vi.fn() }));

const person = (username: string, platform_role: string) => ({
  id: username, username, email: `${username}@x.com`, created_at: null, last_sign_in_at: null, assignment_id: `a-${username}`, platform_role,
});
const row = async (name: string) => within((await screen.findByText(name)).closest('tr')!);
const roles = () => within(screen.getByLabelText('Role')).getAllByRole('option').map((o) => o.textContent);

describe('the account of a SuperAdmin', () => {
  beforeEach(() => {
    vi.mocked(listUsersWithRoles).mockResolvedValue([person('sue', 'SuperAdmin'), person('bob', 'Builder')] as never);
  });

  it('gives an Admin no control, only who can change it, and no such role to give', async () => {
    asRole('Admin');
    render(<PlatformRolesTab />);
    const sue = await row('sue');
    expect(sue.queryByRole('button')).not.toBeInTheDocument();
    expect(sue.getByText('Only a SuperAdmin can change this')).toBeInTheDocument();
    await userEvent.click((await row('bob')).getByRole('button', { name: 'Edit role' }));
    expect(roles()).toEqual(['Admin', 'Builder', 'Viewer']);
  });

  it('can be changed by a SuperAdmin, and a refusal is told at the form', async () => {
    asRole('SuperAdmin');
    vi.mocked(updatePlatformRole).mockRejectedValue(new Error('This is the last SuperAdmin. Appoint another one first.'));
    render(<PlatformRolesTab />);
    await userEvent.click((await row('sue')).getByRole('button', { name: 'Edit role' }));
    expect(roles()).toEqual(['SuperAdmin', 'Admin', 'Builder', 'Viewer']);
    await userEvent.selectOptions(screen.getByLabelText('Role'), 'Admin');
    await userEvent.click(screen.getByRole('button', { name: 'Update' }));
    expect(await within(screen.getByRole('dialog')).findByRole('alert')).toHaveTextContent('This is the last SuperAdmin.');
  });
});
