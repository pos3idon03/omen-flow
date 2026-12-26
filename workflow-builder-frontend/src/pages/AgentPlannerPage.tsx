import { useCallback, useEffect, useState } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import { ArrowLeft } from 'lucide-react';
import TopBar from '../components/layout/TopBar';
import Button from '../components/shared/Button';
import AgentConfigTabs from '../components/agents/AgentConfigTabs';
import AgentPlannerChatPanel from '../components/agents/AgentPlannerChatPanel';
import AgentPlannerSidebar from '../components/agents/AgentPlannerSidebar';
import SimilarAgents from '../components/agents/SimilarAgents';
import ReplacePromptModal from '../components/agents/ReplacePromptModal';
import { useFillPrompt } from '../hooks/useFillPrompt';
import { useSimilarAgents } from '../hooks/useSimilarAgents';
import { useUIStore } from '../stores/uiStore';
import * as agentApi from '../api/agents';
import { getDefaultConfig } from '../utils/nodeDefaults';

interface PlannerLocationState {
  initialIntent?: string;
  initialName?: string;
  initialDescription?: string;
  /** The person was shown the agents that may already do this. */
  hasLooked?: boolean;
  /** The one that was open before the page was loaded again. */
  conversationId?: string | null;
}

const SAVE_LABEL = 'Create agent';

export default function AgentPlannerPage() {
  const navigate = useNavigate();
  const location = useLocation();
  const addToast = useUIStore((s) => s.addToast);
  const state = (location.state || {}) as PlannerLocationState;

  const [name, setName] = useState(state.initialName || '');
  const [description, setDescription] = useState(state.initialDescription || '');
  const [config, setConfig] = useState<Record<string, unknown>>(getDefaultConfig('agent'));
  const [departmentId, setDepartmentId] = useState('');
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState('');
  const [splitPercent, setSplitPercent] = useState(66);
  const [dragging, setDragging] = useState(false);
  const [activeConversationId, setActiveConversationId] = useState(state.conversationId ?? null);
  const { promptFilled, handleUsePrompt, replaceQuestion } = useFillPrompt(config, setConfig, SAVE_LABEL);
  const [sidebarRefreshKey, setSidebarRefreshKey] = useState(0);

  const { similar, look, forget } = useSimilarAgents();
  const [hasLooked, setHasLooked] = useState(!!state.hasLooked);
  /** Beside the planner, which works meanwhile. */
  const handleBegin = useCallback((text: string) => {
    if (!hasLooked) void look(text);
    setHasLooked(false);
  }, [hasLooked, look]);

  const [plannerIntent] = useState(state.initialIntent);

  // The browser keeps the state of the page when it is loaded again: the wish must not be sent a second time then.
  useEffect(() => {
    const { initialName, initialDescription } = state;
    navigate(location.pathname, { replace: true, state: { initialName, initialDescription, conversationId: activeConversationId } });
    // eslint-disable-next-line react-hooks/exhaustive-deps -- it only writes what has changed here
  }, [activeConversationId]);

  const handleSave = useCallback(async (latest: Record<string, unknown> = config) => {
    if (!name.trim()) {
      addToast('Agent name is required', 'error');
      return;
    }
    setSaving(true);
    setSaveError('');
    try {
      const created = await agentApi.createAgent({
        name: name.trim(),
        description: description.trim(),
        config: latest,
      });
      addToast('Agent created', 'success');
      navigate(`/agents/${created.id}`);
    } catch (err) {
      setSaveError((err as Error).message);
    } finally {
      setSaving(false);
    }
  }, [addToast, config, description, name, navigate]);

  const handleMouseDown = useCallback((e: React.MouseEvent) => {
    e.preventDefault();
    setDragging(true);
  }, []);

  const handleMouseMove = useCallback((e: React.MouseEvent<HTMLDivElement>) => {
    if (!dragging) return;
    const rect = e.currentTarget.getBoundingClientRect();
    const pct = ((e.clientY - rect.top) / rect.height) * 100;
    setSplitPercent(Math.min(85, Math.max(30, pct)));
  }, [dragging]);

  const handleMouseUp = useCallback(() => {
    if (dragging) setDragging(false);
  }, [dragging]);

  const handleNewChat = useCallback(() => {
    forget();
    setActiveConversationId(null);
  }, [forget]);

  const handleSelectConversation = useCallback((id: string) => {
    forget();
    setActiveConversationId(id);
  }, [forget]);

  const handleConversationCreated = useCallback((id: string) => {
    setActiveConversationId(id);
    setSidebarRefreshKey((k) => k + 1);
  }, []);

  return (
    <>
      <TopBar title={name.trim() ? `New agent: ${name.trim()}` : 'New agent'}>
        <Button variant="ghost" size="sm" onClick={() => navigate('/agents')}>
          <ArrowLeft size={14} /> Back to Agents
        </Button>
      </TopBar>

      <div className="flex-1 flex flex-col md:flex-row overflow-hidden">
        <AgentPlannerSidebar
          activeConversationId={activeConversationId}
          onSelect={handleSelectConversation}
          onNewChat={handleNewChat}
          refreshKey={sidebarRefreshKey}
        />

        <div
          className="flex-1 flex flex-col overflow-hidden"
          onMouseMove={handleMouseMove}
          onMouseUp={handleMouseUp}
          style={{ userSelect: dragging ? 'none' : 'auto' }}
        >
          <div className="overflow-y-auto p-4 md:p-6" style={{ height: `${splitPercent}%` }}>
            {similar.length > 0 && <div className="mb-4"><SimilarAgents agents={similar} /></div>}
            <AgentConfigTabs
              name={name}
              description={description}
              config={config}
              onNameChange={setName}
              onDescriptionChange={setDescription}
              onConfigChange={setConfig}
              onSave={handleSave}
              saveLabel={SAVE_LABEL}
              saving={saving}
              saveError={saveError}
              promptFilled={promptFilled}
            />
          </div>

          <div
            onMouseDown={handleMouseDown}
            className={`h-2 flex items-center justify-center cursor-row-resize shrink-0 transition-colors
              ${dragging ? 'bg-accent-soft' : 'bg-surface-sunken hover:bg-surface-sunken'}`}
          />

          <div className="overflow-hidden p-4 pt-2" style={{ height: `${100 - splitPercent}%` }}>
            <AgentPlannerChatPanel
              initialIntent={!activeConversationId ? plannerIntent : undefined}
              conversationId={activeConversationId}
              onConversationCreated={handleConversationCreated}
              onBegin={handleBegin}
              onUsePrompt={handleUsePrompt}
            />
          </div>
        </div>
      </div>

      <ReplacePromptModal {...replaceQuestion} />
    </>
  );
}
