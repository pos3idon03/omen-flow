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
import Modal from '../shared/Modal';
import Button from '../shared/Button';
import Input from '../shared/Input';
import Select from '../shared/Select';
import SaveError from '../shared/SaveError';

const PLATFORM_ROLE_OPTIONS: { value: PlatformRoleType; label: string }[] = [
  { value: 'SuperAdmin', label: 'SuperAdmin' },
  { value: 'Admin', label: 'Admin' },
  { value: 'Builder', label: 'Builder' },
  { value: 'Viewer', label: 'Viewer' },
];

const ROLE_BADGES: Record<PlatformRoleType, string> = {
  SuperAdmin: 'bg-spotify-red/20 text-spotify-red',
  Admin: 'bg-spotify-yellow/20 text-spotify-yellow',
  Builder: 'bg-spotify-green/20 text-spotify-green',
  Viewer: 'bg-spotify-silver/20 text-spotify-silver',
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
    if (!confirm(`Delete user "${u.username}" permanently? This cannot be undone.`)) return;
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
      alert(`Recovery email sent to ${result.email}`);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Password reset failed');
    }
  };

  const handleResetMfa = async (u: UserWithRole) => {
    if (!confirm(`Reset MFA for "${u.username}"? They will need to set up 2FA again.`)) return;
    try {
      const result = await adminApi.resetMfa(u.id);
      setError(null);
      alert(`MFA has been reset for ${result.email}`);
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
        <h3 className="text-sm font-semibold text-spotify-white">Platform Role Assignments</h3>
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
        <p className="text-sm text-spotify-red mb-3" role="alert">
          {error}
        </p>
      )}

      {loading ? (
        <p className="text-spotify-silver text-sm">Loading…</p>
      ) : (
        <div className="space-y-2">
          {SECTION_ORDER.map((key) => {
            const sectionUsers = groups[key];
            if (sectionUsers.length === 0) return null;
            const isCollapsed = collapsed.has(key);
            return (
              <div
                key={key}
                className="border border-spotify-gray/50 rounded-lg overflow-hidden"
              >
                <button
                  type="button"
                  onClick={() => toggleSection(key)}
                  className="flex items-center gap-3 w-full px-4 py-3 bg-spotify-gray/30 hover:bg-spotify-gray/50 transition-colors text-left"
                >
                  {isCollapsed ? (
                    <ChevronRight size={16} className="text-spotify-silver" />
                  ) : (
                    <ChevronDown size={16} className="text-spotify-silver" />
                  )}
                  <span
                    className={`text-sm font-semibold ${
                      key !== 'none'
                        ? `inline-block px-2.5 py-0.5 rounded-full ${ROLE_BADGES[key as PlatformRoleType]}`
                        : 'text-spotify-silver'
                    }`}
                  >
                    {SECTION_LABELS[key]}
                  </span>
                  <span className="text-xs text-spotify-silver ml-auto">
                    {sectionUsers.length} user{sectionUsers.length !== 1 ? 's' : ''}
                  </span>
                </button>

                {!isCollapsed && (
                  <div className="overflow-x-auto">
                    <table className="table-cards w-full text-sm">
                      <thead>
                        <tr className="border-b border-spotify-gray/30 text-left text-xs text-spotify-silver uppercase tracking-wider">
                          <th className="px-4 py-2 font-medium">Username</th>
                          <th className="px-4 py-2 font-medium">Email</th>
                          <th className="px-4 py-2 font-medium">Registered</th>
                          <th className="px-4 py-2 font-medium">Last Login</th>
                          {isAdmin && <th className="px-4 py-2 font-medium text-right">Actions</th>}
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-spotify-gray/30">
                        {sectionUsers.map((u) => (
                          <tr
                            key={u.id}
                            className="hover:bg-spotify-gray/20 transition-colors"
                          >
                            <td className="px-4 py-2.5 text-spotify-white font-medium truncate">
                              {u.username}
                            </td>
                            <td className="px-4 py-2.5 text-spotify-silver truncate">
                              {u.email}
                            </td>
                            <td className="px-4 py-2.5 text-spotify-silver whitespace-nowrap">
                              {formatDate(u.created_at)}
                            </td>
                            <td className="px-4 py-2.5 text-spotify-silver whitespace-nowrap">
                              {formatDate(u.last_sign_in_at)}
                            </td>
                            {isAdmin && (
                              <td className="px-4 py-2.5 text-right">
                                <div className="flex items-center justify-end gap-2">
                                  {u.platform_role === 'SuperAdmin' && !isSuperAdmin ? (
                                    <span className="text-xs text-spotify-silver">Only a SuperAdmin can change this</span>
                                  ) : u.platform_role ? (
                                    <>
                                      <button
                                        type="button"
                                        onClick={() => openEdit(u)}
                                        className="text-spotify-silver hover:text-spotify-white transition-colors"
                                        title="Edit role"
                                      >
                                        <Edit2 size={15} />
                                      </button>
                                      <button
                                        type="button"
                                        onClick={() => void handleResetPassword(u)}
                                        className="text-spotify-silver hover:text-spotify-yellow transition-colors"
                                        title="Reset password"
                                      >
                                        <KeyRound size={15} />
                                      </button>
                                      <button
                                        type="button"
                                        onClick={() => void handleResetMfa(u)}
                                        className="text-spotify-silver hover:text-orange-400 transition-colors"
                                        title="Reset MFA"
                                      >
                                        <ShieldOff size={15} />
                                      </button>
                                      <button
                                        type="button"
                                        onClick={() => void handleDelete(u)}
                                        className="text-spotify-silver hover:text-spotify-red transition-colors"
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
                                        className="inline-flex items-center gap-1.5 text-xs text-spotify-green hover:text-spotify-green-light transition-colors"
                                      >
                                        <UserPlus size={14} />
                                        Assign Role
                                      </button>
                                      <button
                                        type="button"
                                        onClick={() => void handleResetPassword(u)}
                                        className="text-spotify-silver hover:text-spotify-yellow transition-colors"
                                        title="Reset password"
                                      >
                                        <KeyRound size={15} />
                                      </button>
                                      <button
                                        type="button"
                                        onClick={() => void handleResetMfa(u)}
                                        className="text-spotify-silver hover:text-orange-400 transition-colors"
                                        title="Reset MFA"
                                      >
                                        <ShieldOff size={15} />
                                      </button>
                                      <button
                                        type="button"
                                        onClick={() => void handleDelete(u)}
                                        className="text-spotify-silver hover:text-spotify-red transition-colors"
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

      <div className="mt-6 p-4 rounded-lg bg-spotify-black/40 border border-spotify-gray/50">
        <h4 className="text-xs font-semibold text-spotify-silver uppercase tracking-wider mb-2">
          About Platform Roles
        </h4>
        <p className="text-sm text-spotify-silver leading-relaxed">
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
