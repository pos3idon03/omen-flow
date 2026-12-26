import { useEffect, useState, useCallback } from 'react';
import { useParams, useNavigate } from 'react-router-dom';
import { useUIStore } from '../stores/uiStore';
import * as agentApi from '../api/agents';
import type { StandaloneAgent } from '../types/agent';
import TopBar from '../components/layout/TopBar';
import Button from '../components/shared/Button';
import AgentConfigTabs from '../components/agents/AgentConfigTabs';
import PublishingBar from '../components/agents/PublishingBar';
import AgentChatPanel from '../components/agents/AgentChatPanel';
import AgentChatSidebar from '../components/agents/AgentChatSidebar';
import AgentPlannerChatPanel from '../components/agents/AgentPlannerChatPanel';
import AgentPlannerSidebar from '../components/agents/AgentPlannerSidebar';
import ReplacePromptModal from '../components/agents/ReplacePromptModal';
import { useFillPrompt } from '../hooks/useFillPrompt';
import { useCanBuild } from '../hooks/useRole';
import { ArrowLeft, Loader2, GripHorizontal, MessageSquare, Sparkles } from 'lucide-react';

/**
 * Out of sight and out of reach, but with its layout, and so its scroll position. Buttons fade `visibility` too
 * (transition-all): without the other two they would stand over the panel that is shown for a moment.
 */
const HIDDEN = { visibility: 'hidden', opacity: 0, pointerEvents: 'none' } as const;

/** Each agent has a page of its own: nothing of the one that was open before is carried over. */
export default function AgentEditorPage() {
  const { id } = useParams<{ id: string }>();
  return <AgentEditor key={id} id={id} />;
}

function AgentEditor({ id }: { id?: string }) {
  const navigate = useNavigate();
  const addToast = useUIStore((s) => s.addToast);
  const canBuild = useCanBuild();

  const [agent, setAgent] = useState<StandaloneAgent | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState('');

  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [config, setConfig] = useState<Record<string, unknown>>({});
  const [departmentId, setDepartmentId] = useState('');

  const [splitPercent, setSplitPercent] = useState(66);
  const [dragging, setDragging] = useState(false);

  const [selectedThreadId, setSelectedThreadId] = useState<string | null>(null);
  const [sidebarRefreshKey, setSidebarRefreshKey] = useState(0);

  /** The planner stands in the place of the chat. */
  const [planning, setPlanning] = useState(false);
  const [plannerOpened, setPlannerOpened] = useState(false);
  const [plannerConversationId, setPlannerConversationId] = useState<string | null>(null);
  const [plannerRefreshKey, setPlannerRefreshKey] = useState(0);
  const saveLabel = agent?.needs_approval || agent?.draft_state ? 'Save Draft' : 'Save Changes';
  const { promptFilled, handleUsePrompt, replaceQuestion } = useFillPrompt(config, setConfig, saveLabel);

  /** With the agent, or its draft. */
  const fill = useCallback((shown: Pick<StandaloneAgent, 'name' | 'description'> & { config: Record<string, unknown> }) => {
    setName(shown.name);
    setDescription(shown.description);
    setConfig(shown.config);
  }, []);

  const handlePublishing = (updated: StandaloneAgent, isDiscarded: boolean) => {
    setAgent(updated);
    if (isDiscarded) fill(updated);
  };

  useEffect(() => {
    if (!id) return;
    let left = false;
    setLoading(true);
    agentApi
      .getAgent(id)
      .then(async (a) => ({ a, shown: canBuild && a.draft_state ? await agentApi.getDraft(id) : a }))
      .then(({ a, shown }) => {
        if (left) return;
        setAgent(a);
        fill(shown);
        setDepartmentId(a.department_id || '');
      })
      .catch((err) => {
        if (left) return;
        addToast((err as Error).message, 'error');
        navigate('/agents');
      })
      .finally(() => { if (!left) setLoading(false); });
    return () => { left = true; };
  }, [id, canBuild, fill, addToast, navigate]);

  const [followers, setFollowers] = useState(0);
  useEffect(() => {
    if (!id || !canBuild) return;
    let left = false;
    agentApi.usesOfAgent(id).then(
      ({ steps }) => { if (!left) setFollowers(steps.filter((s) => s.state === 'follows').length); },
      () => {}, // only a hint
    );
    return () => { left = true; };
  }, [id, canBuild]);

  const handleSave = useCallback(async (latest: Record<string, unknown> = config) => {
    if (!id || !name.trim()) return;
    setSaving(true);
    setSaveError('');
    try {
      const updated = await agentApi.updateAgent(id, {
        name: name.trim(),
        description: description.trim(),
        config: latest,
      });
      setAgent(updated);
      addToast(updated.draft_state ? 'Draft saved' : 'Agent saved', 'success');
    } catch (err) {
      setSaveError((err as Error).message);
    } finally {
      setSaving(false);
    }
  }, [id, name, description, config, addToast]);

  const handleMouseDown = useCallback((e: React.MouseEvent) => {
    e.preventDefault();
    setDragging(true);
  }, []);

  useEffect(() => {
    if (!dragging) return;
    const handleMouseMove = (e: MouseEvent) => {
      const container = document.getElementById('agent-editor-container');
      if (!container) return;
      const rect = container.getBoundingClientRect();
      const pct = ((e.clientY - rect.top) / rect.height) * 100;
      setSplitPercent(Math.min(85, Math.max(30, pct)));
    };
    const handleMouseUp = () => setDragging(false);
    document.addEventListener('mousemove', handleMouseMove);
    document.addEventListener('mouseup', handleMouseUp);
    return () => {
      document.removeEventListener('mousemove', handleMouseMove);
      document.removeEventListener('mouseup', handleMouseUp);
    };
  }, [dragging]);

  const handleNewChat = useCallback(() => {
    setSelectedThreadId(null);
  }, []);

  const handleSelectThread = useCallback((threadId: string) => {
    setSelectedThreadId(threadId);
  }, []);

  const handleThreadChange = useCallback((threadId: string | null) => {
    setSelectedThreadId(threadId);
    if (threadId) {
      setSidebarRefreshKey((k) => k + 1);
    }
  }, []);

  const handleRunChange = useCallback(() => setSidebarRefreshKey((k) => k + 1), []);

  const handlePlannerConversationCreated = useCallback((conversationId: string) => {
    setPlannerConversationId(conversationId);
    setPlannerRefreshKey((k) => k + 1);
  }, []);

  const handleSwitch = () => {
    setPlanning(!planning);
    setPlannerOpened(true);
  };

  if (loading) {
    return (
      <>
        <TopBar title="Agent Editor" />
        <div className="flex items-center justify-center h-64">
          <Loader2 className="animate-spin text-accent-ink" size={32} />
        </div>
      </>
    );
  }

  if (!agent) return null;

  return (
    <>
      <TopBar title={agent.name || 'Agent Editor'}>
        {canBuild && (
          <Button variant="secondary" size="sm" onClick={handleSwitch}>
            {planning ? <MessageSquare size={14} /> : <Sparkles size={14} />}
            {planning ? 'Back to chat' : 'Plan prompt'}
          </Button>
        )}
        <Button variant="ghost" size="sm" onClick={() => navigate('/agents')}>
          <ArrowLeft size={14} /> Back to Agents
        </Button>
      </TopBar>

      <div className="flex-1 flex flex-col md:flex-row overflow-hidden">
        {planning ? (
          <AgentPlannerSidebar
            activeConversationId={plannerConversationId}
            onSelect={setPlannerConversationId}
            onNewChat={() => setPlannerConversationId(null)}
            refreshKey={plannerRefreshKey}
          />
        ) : (
          <AgentChatSidebar
            agentId={agent.id}
            activeThreadId={selectedThreadId}
            onSelect={handleSelectThread}
            onNewChat={handleNewChat}
            refreshKey={sidebarRefreshKey}
          />
        )}

        <div
          id="agent-editor-container"
          className="flex-1 flex flex-col overflow-hidden"
          style={{ userSelect: dragging ? 'none' : 'auto' }}
        >
          <div
            className="overflow-y-auto p-4 md:p-6"
            style={{ height: `${splitPercent}%` }}
          >
            {canBuild && <PublishingBar agent={agent} followers={followers} onChanged={handlePublishing} />}
            <AgentConfigTabs
              name={name}
              description={description}
              config={config}
              onNameChange={setName}
              onDescriptionChange={setDescription}
              onConfigChange={setConfig}
              onSave={handleSave}
              saveLabel={saveLabel}
              saving={saving}
              saveError={saveError}
              promptFilled={promptFilled}
            />
          </div>

          <div
            onMouseDown={handleMouseDown}
            className={`h-2 flex items-center justify-center cursor-row-resize shrink-0 transition-colors
              ${dragging ? 'bg-accent-soft' : 'bg-surface-sunken hover:bg-surface-sunken'}`}
          >
            <GripHorizontal size={14} className="text-ink-subtle" />
          </div>

          <div
            className="overflow-hidden p-4 pt-2"
            style={{ height: `${100 - splitPercent}%` }}
          >
            {/* Both stay, so that nothing is lost. */}
            <div className="relative h-full">
              <div className="absolute inset-0" style={planning ? HIDDEN : undefined}>
                <AgentChatPanel
                  agentId={agent.id}
                  selectedThreadId={selectedThreadId}
                  onThreadChange={handleThreadChange}
                  onRunChange={handleRunChange}
                  active={!planning}
                  withDraft={canBuild && !!agent.draft_state}
                />
              </div>
              {plannerOpened && (
                <div className="absolute inset-0" style={planning ? undefined : HIDDEN}>
                  <AgentPlannerChatPanel
                    conversationId={plannerConversationId}
                    onConversationCreated={handlePlannerConversationCreated}
                    onUsePrompt={handleUsePrompt}
                    active={planning}
                  />
                </div>
              )}
            </div>
          </div>
        </div>
      </div>

      <ReplacePromptModal {...replaceQuestion} />
    </>
  );
}
