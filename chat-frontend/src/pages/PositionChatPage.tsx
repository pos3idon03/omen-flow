import { useEffect, useState, useCallback, useMemo } from 'react';
import { useParams, useNavigate } from 'react-router-dom';
import ChatView from '../components/chat/ChatView';
import Dropdown from '../components/shared/Dropdown';
import type { DropdownOption } from '../components/shared/Dropdown';
import { useWorkflowStore } from '../stores/workflowStore';
import { useChatStore, setChatNavigate, clearChatNavigate } from '../stores/chatStore';
import { useAuthStore } from '../stores/authStore';
import { listWorkflows } from '../api/workflows';
import { getJobPosition } from '../api/jobPositions';
import type { JobPosition, WorkflowSummary } from '../types/workflow';
import { GitBranch, Bot, BrainCircuit, Loader2, Plus } from 'lucide-react';
import { getJobIcon, getIconColorHex } from '../utils/jobIcons';
import ConversationExportMenu from '../components/shared/ConversationExportMenu';

type PositionMode = 'agents' | 'workflows' | 'free_planning';

const MODE_OPTIONS: DropdownOption[] = [
  { value: 'workflows', label: 'Workflows', icon: <GitBranch size={14} /> },
  { value: 'agents', label: 'Agents', icon: <Bot size={14} /> },
  { value: 'free_planning', label: 'Free Planning', icon: <BrainCircuit size={14} /> },
];

export default function PositionChatPage() {
  const { positionId } = useParams<{ positionId: string }>();
  const navigate = useNavigate();
  const user = useAuthStore((s) => s.user);
  const fetchLLMConfigs = useWorkflowStore((s) => s.fetchLLMConfigs);
  const hydrate = useChatStore((s) => s.hydrate);
  const setMode = useChatStore((s) => s.setMode);
  const setSelectedJobPositionId = useChatStore((s) => s.setSelectedJobPositionId);
  const selectedWorkflowId = useChatStore((s) => s.selectedWorkflowId);
  const setSelectedWorkflowId = useChatStore((s) => s.setSelectedWorkflowId);
  const selectedAgentId = useChatStore((s) => s.selectedAgentId);
  const setSelectedAgentId = useChatStore((s) => s.setSelectedAgentId);
  const positionMode = useChatStore((s) => s.positionMode);
  const setPositionMode = useChatStore((s) => s.setPositionMode);
  const startFreshChat = useChatStore((s) => s.startFreshChat);
  const activeConversationId = useChatStore((s) => s.activeConversationId);
  const chatMessages = useChatStore((s) => s.getActiveMessages());

  const [position, setPosition] = useState<JobPosition | null>(null);
  const [scopedWorkflows, setScopedWorkflows] = useState<WorkflowSummary[]>([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    setChatNavigate(navigate);
    return () => clearChatNavigate();
  }, [navigate]);

  useEffect(() => {
    if (!user?.platform_role) return;
    fetchLLMConfigs();
    hydrate();
  }, [fetchLLMConfigs, hydrate, user?.platform_role]);

  useEffect(() => {
    if (!positionId) return;
    let left = false;
    startFreshChat();
    setSelectedJobPositionId(positionId);
    setMode('auto');
    setLoading(true);

    Promise.all([
      getJobPosition(positionId).catch(() => null),
      listWorkflows(positionId).catch(() => []),
    ]).then(([pos, wfs]) => {
      if (left) return;
      setPosition(pos);
      setScopedWorkflows(wfs);
      setLoading(false);
    });

    return () => {
      left = true;
      setSelectedJobPositionId(null);
      setSelectedWorkflowId(null);
      setSelectedAgentId(null);
    };
  }, [positionId, setSelectedJobPositionId, setMode, setSelectedWorkflowId, setSelectedAgentId, startFreshChat]);

  const handleModeChange = useCallback(
    (mode: string) => {
      setPositionMode(mode as PositionMode);
      if (mode === 'workflows') {
        setMode('auto');
      } else {
        setMode('manual');
      }
    },
    [setPositionMode, setMode],
  );

  const handleWorkflowChange = useCallback(
    (workflowId: string) => {
      if (workflowId) {
        setSelectedWorkflowId(workflowId);
        setMode('manual');
      } else {
        setSelectedWorkflowId(null);
        setMode('auto');
      }
    },
    [setSelectedWorkflowId, setMode],
  );

  const handleAgentChange = useCallback(
    (agentId: string) => {
      setSelectedAgentId(agentId || null);
    },
    [setSelectedAgentId],
  );

  const handleNewChat = useCallback(() => {
    startFreshChat();
  }, [startFreshChat]);

  const workflowOptions = useMemo<DropdownOption[]>(
    () =>
      scopedWorkflows.map((wf) => ({
        value: wf.id,
        label: wf.name,
      })),
    [scopedWorkflows],
  );

  const agentOptions = useMemo<DropdownOption[]>(
    () =>
      (position?.agents ?? []).map((a) => ({
        value: a.id,
        label: a.name,
        sublabel: a.description,
      })),
    [position],
  );

  if (user && !user.platform_role) {
    return (
      <div className="flex h-full items-center justify-center p-8">
        <div className="max-w-md text-center text-spotify-silver text-sm leading-relaxed">
          Your account does not have a platform role yet. Ask an administrator to assign you in
          Roles Management so you can use chat.
        </div>
      </div>
    );
  }

  if (loading) {
    return (
      <div className="flex h-full items-center justify-center">
        <Loader2 size={28} className="animate-spin text-spotify-green" />
      </div>
    );
  }

  return (
    <div className="flex h-full flex-col overflow-hidden">
      {/* Mode selector bar */}
      <div className="px-4 py-3 low:py-1 border-b border-spotify-gray bg-white shrink-0">
        <div className="flex flex-wrap items-center gap-3">
          {position && (() => {
            const PositionIcon = getJobIcon(position.icon);
            return (
              <div className="flex w-full md:w-auto low:w-auto min-w-0 items-center gap-3 text-sm text-spotify-white font-semibold">
                <div
                  className="w-8 h-8 shrink-0 rounded-full flex items-center justify-center"
                  style={{ backgroundColor: getIconColorHex(position.icon_color) }}
                >
                  <PositionIcon size={16} className="text-white" />
                </div>
                <span className="truncate">{position.name}</span>
              </div>
            );
          })()}
          <div className="w-36 md:w-44">
            <Dropdown
              label=""
              value={positionMode}
              onChange={handleModeChange}
              options={MODE_OPTIONS}
              placeholder="Select mode..."
            />
          </div>
          {positionMode === 'workflows' && (
            <div className="flex-1 min-w-0 md:max-w-xs">
              <Dropdown
                label=""
                value={selectedWorkflowId}
                onChange={handleWorkflowChange}
                options={workflowOptions}
                placeholder="Auto-route (let AI choose)"
                icon={<GitBranch size={16} />}
              />
            </div>
          )}
          {positionMode === 'agents' && (
            <div className="flex-1 min-w-0 md:max-w-xs">
              <Dropdown
                label=""
                value={selectedAgentId}
                onChange={handleAgentChange}
                options={agentOptions}
                placeholder="Select an agent..."
                icon={<Bot size={16} />}
                emptyMessage="No agents allocated to this role"
              />
            </div>
          )}
          {positionMode === 'free_planning' && (
            <div className="flex items-center gap-2 px-3 py-2 rounded-xl bg-spotify-black border border-spotify-gray text-sm text-spotify-lightgray">
              <BrainCircuit size={14} />
              AI orchestrates available agents
            </div>
          )}
          {activeConversationId && (
            <>
              <ConversationExportMenu
                messages={chatMessages.map((m) => ({ role: m.role, content: m.content }))}
              />
              <button
                onClick={handleNewChat}
                className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-sm font-medium
                  text-spotify-green bg-spotify-lavender hover:bg-spotify-green hover:text-white
                  transition-colors shrink-0"
              >
                <Plus size={16} />
                New Chat
              </button>
            </>
          )}
        </div>
      </div>

      {/* Chat area */}
      <div className="flex-1 flex flex-col overflow-hidden">
        <ChatView />
      </div>
    </div>
  );
}
