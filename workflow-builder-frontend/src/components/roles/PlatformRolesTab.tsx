import { useCallback, useEffect, useState } from 'react';
import { useIsAdmin, useIsSuperAdmin } from '../../hooks/useRole';
import {
  Plus,
  Edit2,
  Trash2,
  RefreshCw,
  ChevronDown,
  ChevronRight,
  UserPlus,
  KeyRound,
  ShieldOff,
} from 'lucide-react';
import * as adminApi from '../../api/authAdmin';
import { removeUserFromAllRoles } from '../../api/operationalRoles';
import type { PlatformRoleType, UserWithRole } from '../../types/roles';
import { useUIStore } from '../../stores/uiStore';
import Modal from '../shared/Modal';
import Button from '../shared/Button';
import Input from '../shared/Input';
import Select from '../shared/Select';
import SaveError from '../shared/SaveError';
import { askFirst } from '../shared/askFirst';

const PLATFORM_ROLE_OPTIONS: { value: PlatformRoleType; label: string }[] = [
  { value: 'SuperAdmin', label: 'SuperAdmin' },
  { value: 'Admin', label: 'Admin' },
  { value: 'Builder', label: 'Builder' },
  { value: 'Viewer', label: 'Viewer' },
];

const ROLE_BADGES: Record<PlatformRoleType, string> = {
  SuperAdmin: 'bg-danger-soft text-danger',
  Admin: 'bg-warning-soft text-warning',
  Builder: 'bg-accent-soft text-accent-ink',
  Viewer: 'bg-surface-sunken text-ink-muted',
};

type SectionKey = PlatformRoleType | 'none';

const SECTION_ORDER: SectionKey[] = ['SuperAdmin', 'Admin', 'Builder', 'Viewer', 'none'];

const SECTION_LABELS: Record<SectionKey, string> = {
  SuperAdmin: 'SuperAdmin',
  Admin: 'Admin',
  Builder: 'Builder',
  Viewer: 'Viewer',
  none: 'No role assigned',
};

function groupByRole(users: UserWithRole[]): Record<SectionKey, UserWithRole[]> {
  const groups: Record<SectionKey, UserWithRole[]> = {
    SuperAdmin: [],
    Admin: [],
    Builder: [],
    Viewer: [],
    none: [],
  };
  for (const u of users) {
    const key: SectionKey = u.platform_role ?? 'none';
    groups[key].push(u);
  }
  return groups;
}

function formatDate(iso: string | null): string {
  if (!iso) return '—';
  const d = new Date(iso);
  return d.toLocaleDateString(undefined, { year: 'numeric', month: 'short', day: 'numeric' });
}

type ModalMode = 'add' | 'assign' | 'edit';

export default function PlatformRolesTab() {
  const addToast = useUIStore((s) => s.addToast);
  const isAdmin = useIsAdmin();
  const isSuperAdmin = useIsSuperAdmin();
  const [users, setUsers] = useState<UserWithRole[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [collapsed, setCollapsed] = useState<Set<SectionKey>>(new Set());

  const load = useCallback(async () => {
    setError(null);
    setLoading(true);
    try {
      const data = await adminApi.listUsersWithRoles();
      setUsers(data);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Failed to load users');
      setUsers([]);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const toggleSection = (key: SectionKey) => {
    setCollapsed((prev) => {
      const next = new Set(prev);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  };

  const [modalOpen, setModalOpen] = useState(false);
  const [saveError, setSaveError] = useState('');
  const [modalMode, setModalMode] = useState<ModalMode>('add');
  const [editing, setEditing] = useState<UserWithRole | null>(null);
  const [username, setUsername] = useState('');
  const [email, setEmail] = useState('');
  const [role, setRole] = useState<PlatformRoleType>('Viewer');

  const openAdd = () => {
    setEditing(null);
    setModalMode('add');
    setUsername('');
    setEmail('');
    setSaveError('');
    setModalOpen(true);
  };

  const openAssign = (u: UserWithRole) => {
    setEditing(u);
    setModalMode('assign');
    setUsername(u.username);
    setEmail(u.email);
    setRole('Viewer');
    setSaveError('');
    setModalOpen(true);
  };

  const openEdit = (u: UserWithRole) => {
    setEditing(u);
    setModalMode('edit');
    setUsername(u.username);
    setEmail(u.email);
    setRole(u.platform_role!);
    setSaveError('');
    setModalOpen(true);
  };

  const handleSave = async () => {
    setSaveError('');
    try {
      if (modalMode === 'add') {
        if (!username.trim() || !email.trim()) return;
        await adminApi.createUser({ username: username.trim(), email: email.trim() });
      } else if (modalMode === 'edit' && editing?.assignment_id) {
        await adminApi.updatePlatformRole(editing.assignment_id, role);
      } else if (modalMode === 'assign' && editing) {
        await adminApi.createPlatformRole({ user_id: editing.id, role });
      }
      setModalOpen(false);
      await load();
    } catch (e) {
      setSaveError(e instanceof Error ? e.message : 'Save failed');
    }
  };

  const handleDelete = async (u: UserWithRole) => {
    if (!await askFirst({ title: `Delete user "${u.username}" permanently?`, text: 'This cannot be undone.', action: 'Delete', danger: true })) return;
    try {
      await removeUserFromAllRoles(u.id);
      await adminApi.deleteUser(u.id);
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Delete failed');
    }
  };

  const handleResetPassword = async (u: UserWithRole) => {
    try {
      const result = await adminApi.resetPassword(u.id);
      setError(null);
      addToast(`Recovery email sent to ${result.email}`, 'success');
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Password reset failed');
    }
  };

  const handleResetMfa = async (u: UserWithRole) => {
    if (!await askFirst({ title: `Reset MFA for "${u.username}"?`, text: 'They will need to set up 2FA again.', action: 'Reset MFA', danger: true })) return;
    try {
      const result = await adminApi.resetMfa(u.id);
      setError(null);
      addToast(`MFA has been reset for ${result.email}`, 'success');
    } catch (e) {
      setError(e instanceof Error ? e.message : 'MFA reset failed');
    }
  };

  const groups = groupByRole(users);

  const modalTitle =
    modalMode === 'edit'
      ? 'Edit Platform Role'
      : modalMode === 'assign'
        ? 'Assign Platform Role'
        : 'Add User';

  const saveDisabled =
    modalMode === 'add' ? !username.trim() || !email.trim() : !username.trim();

  const saveLabel =
    modalMode === 'edit' ? 'Update' : modalMode === 'assign' ? 'Assign' : 'Add';

  return (
    <>
      <div className="flex items-center justify-between mb-4">
        <h3 className="text-sm font-semibold text-ink">Platform Role Assignments</h3>
        <div className="flex gap-2">
          <Button size="sm" variant="ghost" onClick={() => void load()} title="Refresh">
            <RefreshCw size={14} />
          </Button>
          {isAdmin && (
            <Button size="sm" onClick={openAdd}>
              <Plus size={14} />
              Add User
            </Button>
          )}
        </div>
      </div>

      {error && (
        <p className="text-sm text-danger mb-3" role="alert">
          {error}
        </p>
      )}

      {loading ? (
        <p className="text-ink-muted text-sm">Loading…</p>
      ) : (
        <div className="space-y-2">
          {SECTION_ORDER.map((key) => {
            const sectionUsers = groups[key];
            if (sectionUsers.length === 0) return null;
            const isCollapsed = collapsed.has(key);
            return (
              <div
                key={key}
                className="border border-line rounded-lg overflow-hidden"
              >
                <button
                  type="button"
                  onClick={() => toggleSection(key)}
                  className="flex items-center gap-3 w-full px-4 py-3 bg-surface-sunken/60 hover:bg-surface-sunken transition-colors text-left"
                >
                  {isCollapsed ? (
                    <ChevronRight size={16} className="text-ink-muted" />
                  ) : (
                    <ChevronDown size={16} className="text-ink-muted" />
                  )}
                  <span
                    className={`text-sm font-semibold ${
                      key !== 'none'
                        ? `inline-block px-2.5 py-0.5 rounded-full ${ROLE_BADGES[key as PlatformRoleType]}`
                        : 'text-ink-muted'
                    }`}
                  >
                    {SECTION_LABELS[key]}
                  </span>
                  <span className="text-xs text-ink-muted ml-auto">
                    {sectionUsers.length} user{sectionUsers.length !== 1 ? 's' : ''}
                  </span>
                </button>

                {!isCollapsed && (
                  <div className="overflow-x-auto">
                    <table className="table-cards w-full text-sm">
                      <thead>
                        <tr className="border-b border-line text-left text-xs text-ink-muted">
                          <th className="px-4 py-2 font-medium">Username</th>
                          <th className="px-4 py-2 font-medium">Email</th>
                          <th className="px-4 py-2 font-medium">Registered</th>
                          <th className="px-4 py-2 font-medium">Last Login</th>
                          {isAdmin && <th className="px-4 py-2 font-medium text-right">Actions</th>}
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-line">
                        {sectionUsers.map((u) => (
                          <tr
                            key={u.id}
                            className="hover:bg-surface-sunken/60 transition-colors"
                          >
                            <td className="px-4 py-2.5 text-ink font-medium truncate">
                              {u.username}
                            </td>
                            <td className="px-4 py-2.5 text-ink-muted truncate">
                              {u.email}
                            </td>
                            <td className="px-4 py-2.5 text-ink-muted whitespace-nowrap">
                              {formatDate(u.created_at)}
                            </td>
                            <td className="px-4 py-2.5 text-ink-muted whitespace-nowrap">
                              {formatDate(u.last_sign_in_at)}
                            </td>
                            {isAdmin && (
                              <td className="px-4 py-2.5 text-right">
                                <div className="flex items-center justify-end gap-2">
                                  {u.platform_role === 'SuperAdmin' && !isSuperAdmin ? (
                                    <span className="text-xs text-ink-muted">Only a SuperAdmin can change this</span>
                                  ) : u.platform_role ? (
                                    <>
                                      <button
                                        type="button"
                                        onClick={() => openEdit(u)}
                                        className="text-ink-muted hover:text-ink transition-colors"
                                        title="Edit role"
                                      >
                                        <Edit2 size={15} />
                                      </button>
                                      <button
                                        type="button"
                                        onClick={() => void handleResetPassword(u)}
                                        className="text-ink-muted hover:text-warning transition-colors"
                                        title="Reset password"
                                      >
                                        <KeyRound size={15} />
                                      </button>
                                      <button
                                        type="button"
                                        onClick={() => void handleResetMfa(u)}
                                        className="text-ink-muted hover:text-warning transition-colors"
                                        title="Reset MFA"
                                      >
                                        <ShieldOff size={15} />
                                      </button>
                                      <button
                                        type="button"
                                        onClick={() => void handleDelete(u)}
                                        className="text-ink-muted hover:text-danger transition-colors"
                                        title="Delete user"
                                      >
                                        <Trash2 size={15} />
                                      </button>
                                    </>
                                  ) : (
                                    <>
                                      <button
                                        type="button"
                                        onClick={() => openAssign(u)}
                                        className="inline-flex items-center gap-1.5 text-xs text-accent-ink hover:text-accent-ink transition-colors"
                                      >
                                        <UserPlus size={14} />
                                        Assign Role
                                      </button>
                                      <button
                                        type="button"
                                        onClick={() => void handleResetPassword(u)}
                                        className="text-ink-muted hover:text-warning transition-colors"
                                        title="Reset password"
                                      >
                                        <KeyRound size={15} />
                                      </button>
                                      <button
                                        type="button"
                                        onClick={() => void handleResetMfa(u)}
                                        className="text-ink-muted hover:text-warning transition-colors"
                                        title="Reset MFA"
                                      >
                                        <ShieldOff size={15} />
                                      </button>
                                      <button
                                        type="button"
                                        onClick={() => void handleDelete(u)}
                                        className="text-ink-muted hover:text-danger transition-colors"
                                        title="Delete user"
                                      >
                                        <Trash2 size={15} />
                                      </button>
                                    </>
                                  )}
                                </div>
                              </td>
                            )}
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}

      <div className="mt-6 p-4 rounded-lg bg-canvas border border-line">
        <h4 className="text-xs font-semibold text-ink-muted mb-2">
          About Platform Roles
        </h4>
        <p className="text-sm text-ink-muted leading-relaxed">
          Platform Roles control who can build and edit workflows. Everyone listed here also has access
          to the chat app. Changes are stored in the auth service (Admin or SuperAdmin only).
        </p>
      </div>

      <Modal open={modalOpen} onClose={() => setModalOpen(false)} title={modalTitle}>
        <div className="space-y-4">
          {modalMode === 'add' ? (
            <>
              <Input
                label="Username"
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                placeholder="Enter username"
              />
              <Input
                label="Email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="Enter email address"
                type="email"
              />
            </>
          ) : (
            <>
              <Input
                label="Username"
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                placeholder="Registered username"
                disabled
              />
              <Select
                label="Role"
                value={role}
                onChange={(e) => setRole(e.target.value as PlatformRoleType)}
                options={PLATFORM_ROLE_OPTIONS.filter((o) => isSuperAdmin || o.value !== 'SuperAdmin')}
              />
            </>
          )}
          <SaveError text={saveError} />
          <div className="flex justify-end gap-3 pt-2">
            <Button variant="ghost" size="sm" onClick={() => setModalOpen(false)}>
              Cancel
            </Button>
            <Button size="sm" onClick={() => void handleSave()} disabled={saveDisabled}>
              {saveLabel}
            </Button>
          </div>
        </div>
      </Modal>
    </>
  );
}
