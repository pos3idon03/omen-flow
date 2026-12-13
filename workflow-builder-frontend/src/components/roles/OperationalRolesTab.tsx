import { useCallback, useEffect, useState } from 'react';
import { useIsAdmin } from '../../hooks/useRole';
import { Plus, Trash2, ChevronDown, ChevronRight, UserPlus } from 'lucide-react';
import { useRolesStore } from '../../stores/rolesStore';
import { listUsers, type AdminUserSummary } from '../../api/authAdmin';
import { isLost, LOST_REQUEST } from '../../utils/failedRequest';
import Modal from '../shared/Modal';
import Button from '../shared/Button';
import Input from '../shared/Input';
import Select from '../shared/Select';

function Failure({ text }: { text: string }) {
  return text ? <p role="alert" className="text-sm text-spotify-red break-words">{text}</p> : null;
}

export default function OperationalRolesTab() {
  const roles = useRolesStore((s) => s.operationalRoles);
  const loading = useRolesStore((s) => s.loading);
  const fetchRoles = useRolesStore((s) => s.fetchOperationalRoles);
  const createRole = useRolesStore((s) => s.createOperationalRole);
  const deleteRole = useRolesStore((s) => s.deleteOperationalRole);
  const addMember = useRolesStore((s) => s.addMember);
  const removeMember = useRolesStore((s) => s.removeMember);

  const isAdmin = useIsAdmin();
  const [expandedRoleId, setExpandedRoleId] = useState<string | null>(null);
  const [createModalOpen, setCreateModalOpen] = useState(false);
  const [memberModalRoleId, setMemberModalRoleId] = useState<string | null>(null);

  const [roleName, setRoleName] = useState('');
  const [roleDescription, setRoleDescription] = useState('');

  const [users, setUsers] = useState<AdminUserSummary[]>([]);
  const [selectedUserId, setSelectedUserId] = useState('');
  const [userSearch, setUserSearch] = useState('');

  const [loadError, setLoadError] = useState('');
  /** Why the last change failed. It is shown in the dialog when one is open. */
  const [error, setError] = useState('');
  /** Whether a change is on its way. Another one waits for it. */
  const [saving, setSaving] = useState(false);

  const load = useCallback(() => {
    setLoadError('');
    fetchRoles().catch((err: Error) => setLoadError(err.message || 'The roles could not be loaded.'));
  }, [fetchRoles]);

  useEffect(load, [load]);

  /** Makes a change, or shows why it failed. Resolves to whether it was made. */
  const change = async (request: () => Promise<unknown>): Promise<boolean> => {
    setError('');
    setSaving(true);
    try {
      await request();
      return true;
    } catch (err) {
      setError(isLost(err) ? LOST_REQUEST : (err as Error).message || 'This could not be changed.');
      return false;
    } finally {
      setSaving(false);
    }
  };

  const closeModal = () => {
    setError('');
    setCreateModalOpen(false);
    setMemberModalRoleId(null);
  };

  const openCreateModal = () => {
    setError('');
    setRoleName('');
    setRoleDescription('');
    setCreateModalOpen(true);
  };

  const handleCreate = async () => {
    if (!roleName.trim()) return;
    if (await change(() => createRole(roleName.trim(), roleDescription.trim()))) closeModal();
  };

  const openMemberModal = async (roleId: string) => {
    setError('');
    setMemberModalRoleId(roleId);
    setSelectedUserId('');
    setUserSearch('');
    try {
      const data = await listUsers();
      setUsers(data);
    } catch (err) {
      setUsers([]);
      setError((err as Error).message || 'The users could not be loaded.');
    }
  };

  const handleAddMember = async () => {
    if (!memberModalRoleId || !selectedUserId) return;
    const user = users.find((u) => u.id === selectedUserId);
    if (!user) return;
    if (await change(() => addMember(memberModalRoleId, user.id, user.username, user.email))) closeModal();
  };

  const toggleExpand = (roleId: string) => {
    setExpandedRoleId((prev) => (prev === roleId ? null : roleId));
  };

  const filteredUsers = userSearch
    ? users.filter(
        (u) =>
          u.username.toLowerCase().includes(userSearch.toLowerCase()) ||
          u.email.toLowerCase().includes(userSearch.toLowerCase()),
      )
    : users;

  return (
    <>
      <div className="flex items-center justify-between mb-4">
        <h3 className="text-sm font-semibold text-spotify-white">
          Operational Roles
        </h3>
        {isAdmin && (
          <Button size="sm" onClick={openCreateModal} disabled={saving}>
            <Plus size={14} />
            Create Role
          </Button>
        )}
      </div>

      {error && !createModalOpen && !memberModalRoleId && <div className="mb-3"><Failure text={error} /></div>}

      {loadError && (
        <div className="mb-3 flex flex-wrap items-center gap-3">
          <Failure text={loadError} />
          <Button size="sm" variant="secondary" onClick={load}>Try again</Button>
        </div>
      )}

      {loading && roles.length === 0 && (
        <p className="text-sm text-spotify-silver py-8 text-center">Loading...</p>
      )}

      {!loading && !loadError && roles.length === 0 && (
        <p className="text-sm text-spotify-silver py-8 text-center">
          No operational roles defined yet.
          {isAdmin ? ' Click "Create Role" to get started.' : ' An administrator can add them.'}
        </p>
      )}

      <div className="space-y-2">
        {roles.map((role) => {
          const isExpanded = expandedRoleId === role.id;
          return (
            <div
              key={role.id}
              className="bg-spotify-darkgray rounded-lg border border-spotify-gray/50 overflow-hidden"
            >
              <div className="flex items-center pr-4 hover:bg-spotify-gray/30 transition-colors">
                <button
                  type="button"
                  aria-expanded={isExpanded}
                  onClick={() => toggleExpand(role.id)}
                  className="flex flex-1 min-w-0 items-center gap-2 px-4 py-3 text-left focus-visible:outline focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-spotify-green"
                >
                  {isExpanded ? (
                    <ChevronDown size={16} className="shrink-0 text-spotify-lightgray" />
                  ) : (
                    <ChevronRight size={16} className="shrink-0 text-spotify-lightgray" />
                  )}
                  <span className="flex-1 min-w-0">
                    <span className="block text-sm font-medium text-spotify-white">{role.name}</span>
                    {role.description && (
                      <span className="block text-xs text-spotify-silver mt-0.5">{role.description}</span>
                    )}
                  </span>
                  <span className="shrink-0 text-xs text-spotify-lightgray">
                    {role.members.length} member{role.members.length !== 1 ? 's' : ''}
                  </span>
                </button>
                {isAdmin && (
                  <button
                    type="button"
                    onClick={() => void change(() => deleteRole(role.id))}
                    disabled={saving}
                    className="text-spotify-silver hover:text-spotify-red transition-colors p-1 disabled:opacity-50"
                    aria-label={`Delete ${role.name}`}
                    title="Delete role"
                  >
                    <Trash2 size={14} />
                  </button>
                )}
              </div>

              {isExpanded && (
                <div className="px-4 pb-3 border-t border-spotify-gray/40">
                  <div className="flex items-center justify-between mt-3 mb-2">
                    <span className="text-xs text-spotify-silver uppercase tracking-wider">
                      Members
                    </span>
                    {isAdmin && (
                      <button
                        onClick={() => openMemberModal(role.id)}
                        disabled={saving}
                        className="flex items-center gap-1 text-xs text-spotify-green hover:text-spotify-green/80 transition-colors disabled:opacity-50"
                      >
                        <UserPlus size={12} />
                        Add Member
                      </button>
                    )}
                  </div>
                  {role.members.length === 0 ? (
                    <p className="text-xs text-spotify-lightgray py-2">No members assigned.</p>
                  ) : (
                    <div className="space-y-1">
                      {role.members.map((m) => (
                        <div
                          key={m.id}
                          className="flex items-center justify-between py-1.5 px-2 rounded hover:bg-spotify-gray/20"
                        >
                          <div>
                            <span className="text-sm text-spotify-white">{m.username}</span>
                            <span className="text-xs text-spotify-silver ml-2">{m.email}</span>
                          </div>
                          {isAdmin && (
                            <button
                              onClick={() => void change(() => removeMember(role.id, m.id))}
                              disabled={saving}
                              className="text-spotify-silver hover:text-spotify-red transition-colors disabled:opacity-50"
                              title={`Remove ${m.username}`}
                            >
                              <Trash2 size={13} />
                            </button>
                          )}
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              )}
            </div>
          );
        })}
      </div>

      <div className="mt-6 p-4 rounded-lg bg-spotify-black/40 border border-spotify-gray/50">
        <h4 className="text-xs font-semibold text-spotify-silver uppercase tracking-wider mb-2">
          About Operational Roles
        </h4>
        <p className="text-sm text-spotify-silver leading-relaxed">
          Operational Roles define reusable groups of approvers. When a workflow
          reaches an approval step, only members assigned to the configured
          operational role can review and approve or reject the pending action.
          Create roles like "Finance Approval" or "Legal Review" and assign
          the appropriate users.
        </p>
      </div>

      {/* Create Role Modal */}
      <Modal
        open={createModalOpen}
        onClose={closeModal}
        title="Create Operational Role"
      >
        <div className="space-y-4">
          <Input
            label="Role Name"
            value={roleName}
            onChange={(e) => setRoleName(e.target.value)}
            placeholder="e.g. Finance Approval"
          />
          <Input
            label="Description"
            value={roleDescription}
            onChange={(e) => setRoleDescription(e.target.value)}
            placeholder="e.g. Users who can approve financial transactions"
          />
          <Failure text={error} />
          <div className="flex justify-end gap-3 pt-2">
            <Button variant="ghost" size="sm" onClick={closeModal}>
              Cancel
            </Button>
            <Button size="sm" onClick={handleCreate} disabled={!roleName.trim() || saving}>
              {saving ? 'Creating...' : 'Create'}
            </Button>
          </div>
        </div>
      </Modal>

      {/* Add Member Modal */}
      <Modal
        open={memberModalRoleId !== null}
        onClose={closeModal}
        title="Add Member"
      >
        <div className="space-y-4">
          <Input
            label="Search Users"
            value={userSearch}
            onChange={(e) => setUserSearch(e.target.value)}
            placeholder="Search by name or email..."
          />
          <Select
            label="Select User"
            value={selectedUserId}
            onChange={(e) => setSelectedUserId(e.target.value)}
            options={[
              { value: '', label: '— Select a user —' },
              ...filteredUsers.map((u) => ({
                value: u.id,
                label: `${u.username} (${u.email})`,
              })),
            ]}
          />
          <Failure text={error} />
          <div className="flex justify-end gap-3 pt-2">
            <Button variant="ghost" size="sm" onClick={closeModal}>
              Cancel
            </Button>
            <Button size="sm" onClick={handleAddMember} disabled={!selectedUserId || saving}>
              {saving ? 'Adding...' : 'Add'}
            </Button>
          </div>
        </div>
      </Modal>
    </>
  );
}
