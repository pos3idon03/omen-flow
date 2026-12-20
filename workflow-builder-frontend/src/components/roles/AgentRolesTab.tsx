import { useCallback, useEffect, useMemo, useState } from 'react';
import { useCanBuild } from '../../hooks/useRole';
import { Edit2, RefreshCw } from 'lucide-react';
import * as adminApi from '../../api/authAdmin';
import * as agentAccessApi from '../../api/agentAccess';
import { listAgents } from '../../api/agents';
import type { UserWithRole } from '../../types/roles';
import { FULL_ACCESS_ROLES } from '../../types/roles';
import type { StandaloneAgent } from '../../types/agent';
import type { AgentAccessRow } from '../../api/agentAccess';
import Modal from '../shared/Modal';
import Button from '../shared/Button';

export default function AgentRolesTab() {
  const canBuild = useCanBuild();
  const [users, setUsers] = useState<UserWithRole[]>([]);
  const [agentGrants, setAgentGrants] = useState<AgentAccessRow[]>([]);
  const [agents, setAgents] = useState<StandaloneAgent[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setError(null);
    setLoading(true);
    try {
      const [u, grants, agentList] = await Promise.all([
        adminApi.listUsersWithRoles(),
        agentAccessApi.listAgentAccess(),
        listAgents(),
      ]);
      setUsers(u);
      setAgentGrants(grants);
      setAgents(agentList.agents);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Failed to load data');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const accessByUser = useMemo(() => {
    const map = new Map<string, AgentAccessRow[]>();
    for (const g of agentGrants) {
      const list = map.get(g.user_id) ?? [];
      list.push(g);
      map.set(g.user_id, list);
    }
    return map;
  }, [agentGrants]);

  const [modalOpen, setModalOpen] = useState(false);
  const [editingUser, setEditingUser] = useState<UserWithRole | null>(null);
  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set());
  const [saving, setSaving] = useState(false);

  const openEdit = (user: UserWithRole) => {
    setEditingUser(user);
    const existing = accessByUser.get(user.id) ?? [];
    setSelectedIds(new Set(existing.map((g) => g.agent_id)));
    setModalOpen(true);
  };

  const toggleAgent = (id: string) => {
    setSelectedIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  const handleSave = async () => {
    if (!editingUser) return;
    setSaving(true);
    try {
      const agentList = agents
        .filter((a) => selectedIds.has(a.id))
        .map((a) => ({ agent_id: a.id, agent_name: a.name }));
      await agentAccessApi.syncUserAgentAccess(
        editingUser.id,
        agentList,
        editingUser.username,
        editingUser.email,
      );
      setModalOpen(false);
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Save failed');
    } finally {
      setSaving(false);
    }
  };

  const hasFullAccess = (user: UserWithRole) =>
    user.platform_role != null &&
    FULL_ACCESS_ROLES.includes(user.platform_role);

  const agentCount = (user: UserWithRole) => {
    if (hasFullAccess(user)) return null;
    return (accessByUser.get(user.id) ?? []).length;
  };

  return (
    <>
      <div className="flex items-center justify-between mb-4">
        <h3 className="text-sm font-semibold text-spotify-white">Agent Access</h3>
        <Button size="sm" variant="ghost" onClick={() => void load()} title="Refresh">
          <RefreshCw size={14} />
        </Button>
      </div>

      {error && (
        <p className="text-sm text-spotify-red mb-3" role="alert">
          {error}
        </p>
      )}

      {loading ? (
        <p className="text-spotify-silver text-sm">Loading…</p>
      ) : (
        <div className="overflow-x-auto">
          <table className="table-cards w-full text-sm text-left">
            <thead>
              <tr className="border-b border-spotify-gray text-spotify-lightgray text-xs uppercase tracking-wider">
                <th className="py-3 px-4">Username</th>
                <th className="py-3 px-4">Email</th>
                <th className="py-3 px-4">Agents</th>
                <th className="py-3 px-4 text-right">Actions</th>
              </tr>
            </thead>
            <tbody>
              {users.length === 0 && (
                <tr>
                  <td colSpan={4} className="py-8 text-center text-spotify-silver text-sm">
                    No users found.
                  </td>
                </tr>
              )}
              {users.map((u) => {
                const full = hasFullAccess(u);
                const count = agentCount(u);
                return (
                  <tr
                    key={u.id}
                    className="border-b border-spotify-gray/50 hover:bg-spotify-gray/30 transition-colors"
                  >
                    <td className="py-3 px-4 text-spotify-white">{u.username}</td>
                    <td className="py-3 px-4 text-spotify-silver">{u.email}</td>
                    <td className="py-3 px-4">
                      {full ? (
                        <span className="inline-block px-2.5 py-0.5 rounded-full text-xs font-medium bg-spotify-green/20 text-spotify-green">
                          All
                        </span>
                      ) : (
                        <span className="inline-block px-2.5 py-0.5 rounded-full text-xs font-medium bg-spotify-silver/20 text-spotify-silver">
                          {count}
                        </span>
                      )}
                    </td>
                    <td className="py-3 px-4 text-right">
                      {full || !canBuild ? (
                        <span
                          className="text-xs text-spotify-silver"
                          title={full ? 'Privileged roles have access to all agents' : 'Needs the Builder role'}
                        >
                          —
                        </span>
                      ) : (
                        <button
                          type="button"
                          onClick={() => openEdit(u)}
                          className="text-spotify-silver hover:text-spotify-white transition-colors"
                          title="Edit agent access"
                        >
                          <Edit2 size={15} />
                        </button>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}

      <div className="mt-6 p-4 rounded-lg bg-spotify-black/40 border border-spotify-gray/50">
        <h4 className="text-xs font-semibold text-spotify-silver uppercase tracking-wider mb-2">
          About Agent Access
        </h4>
        <p className="text-sm text-spotify-silver leading-relaxed">
          SuperAdmin, Admin, and Builder roles have access to all agents by default.
          Viewers and users without a platform role must be granted access individually.
          Use the edit button to manage per-user agent access. This also controls which
          agents the Deep Agent orchestrator can invoke on behalf of a user.
        </p>
      </div>

      <Modal
        open={modalOpen}
        onClose={() => setModalOpen(false)}
        title={`Agent Access — ${editingUser?.username ?? ''}`}
      >
        <div className="space-y-4 max-h-[70vh] overflow-y-auto pr-1">
          <p className="text-xs text-spotify-silver">
            Select the agents this user can access.
          </p>
          <div className="space-y-2 rounded-lg border border-spotify-gray/50 p-3 max-h-64 overflow-y-auto">
            {agents.map((a) => (
              <label
                key={a.id}
                className="flex items-center gap-2 text-sm text-spotify-white cursor-pointer hover:bg-spotify-gray/20 rounded px-2 py-1 transition-colors"
              >
                <input
                  type="checkbox"
                  checked={selectedIds.has(a.id)}
                  onChange={() => toggleAgent(a.id)}
                  className="rounded border-spotify-gray accent-spotify-green"
                />
                <span>{a.name}</span>
                {a.description && (
                  <span className="text-xs text-spotify-silver ml-1 truncate">
                    — {a.description}
                  </span>
                )}
              </label>
            ))}
            {agents.length === 0 && (
              <p className="text-spotify-silver text-xs">No agents available.</p>
            )}
          </div>
          <div className="flex justify-end gap-3 pt-2">
            <Button variant="ghost" size="sm" onClick={() => setModalOpen(false)}>
              Cancel
            </Button>
            <Button size="sm" onClick={() => void handleSave()} disabled={saving}>
              {saving ? 'Saving…' : 'Save'}
            </Button>
          </div>
        </div>
      </Modal>
    </>
  );
}
