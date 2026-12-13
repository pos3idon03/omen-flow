import { useCallback, useMemo, useState } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import { ArrowLeft } from 'lucide-react';
import TopBar from '../components/layout/TopBar';
import Button from '../components/shared/Button';
import Modal from '../components/shared/Modal';
import AgentConfigTabs from '../components/agents/AgentConfigTabs';
import AgentPlannerChatPanel from '../components/agents/AgentPlannerChatPanel';
import AgentPlannerSidebar from '../components/agents/AgentPlannerSidebar';
import { useUIStore } from '../stores/uiStore';
import * as agentApi from '../api/agents';
import { AGENT_DEFAULT_PROMPT, getDefaultConfig } from '../utils/nodeDefaults';
import type { PlannedPrompt } from '../utils/parsePlannedPrompt';
import { useToolStore } from '../stores/toolStore';
import type { PromptConfig } from '../types/node';
import type { ToolResponse } from '../types/tool';

interface PlannerLocationState {
  initialIntent?: string;
  initialName?: string;
  initialDescription?: string;
}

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
  const [activeConversationId, setActiveConversationId] = useState<string | null>(null);
  const [promptFilled, setPromptFilled] = useState(0);
  /** A prompt of the planner that would replace what the person wrote: it waits for their answer. */
  const [promptToConfirm, setPromptToConfirm] = useState<PlannedPrompt | null>(null);
  const tools = useToolStore((s) => s.tools);
  const [sidebarRefreshKey, setSidebarRefreshKey] = useState(0);

  const plannerIntent = useMemo(() => state.initialIntent || '', [state.initialIntent]);

  const handleSave = useCallback(async () => {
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
        config,
      });
      addToast('Agent created', 'success');
      navigate(`/agents/${created.id}`);
    } catch (err) {
      setSaveError((err as Error).message);
    } finally {
      setSaving(false);
    }
  }, [addToast, config, description, name, navigate]);

  const fillPrompt = ({ fields, tools: names }: PlannedPrompt) => {
    const same = (a: string, b: string) => a.trim().toLowerCase() === b.trim().toLowerCase();
    const skills = (config.skills as string[]) || [];
    // The planner reads both names of a tool and may use either.
    const isNamed = (t: ToolResponse, name: string) => same(name, t.name) || same(name, t.source_tool || '');
    const found = tools.filter((t) => !skills.includes(t.id) && names.some((name) => isNamed(t, name)));
    const missing = names.filter((name) => !tools.some((t) => isNamed(t, name)));

    setConfig({
      ...config,
      prompt: { ...(config.prompt as PromptConfig), ...fields },
      // Still linked, saving would write this prompt over the one of the library.
      prompt_id: undefined,
      skills: [...skills, ...found.map((t) => t.id)],
    });
    setPromptToConfirm(null);
    setPromptFilled((n) => n + 1);
    addToast([
      'The prompt is in the Prompt tab. It is not saved yet.',
      found.length > 0 && `Tools added: ${found.map((t) => t.name).join(', ')}.`,
      missing.length > 0 && `Not found: ${missing.join(', ')}. Add what you need in the Skills tab.`,
      config.prompt_id && 'The prompt of the library stays as it was and is not linked any more.',
    ].filter(Boolean).join(' '), missing.length > 0 ? 'info' : 'success');
  };

  const handleUsePrompt = (planned: PlannedPrompt) => {
    const now = config.prompt as PromptConfig;
    const replacesOwnText = (Object.keys(planned.fields) as (keyof PlannedPrompt['fields'])[]).some((key) => {
      const text = now[key]?.trim();
      return text && text !== AGENT_DEFAULT_PROMPT[key].trim() && text !== planned.fields[key];
    });
    if (replacesOwnText) setPromptToConfirm(planned);
    else fillPrompt(planned);
  };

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
    setActiveConversationId(null);
  }, []);

  const handleSelectConversation = useCallback((id: string) => {
    setActiveConversationId(id);
  }, []);

  const handleConversationCreated = useCallback((id: string) => {
    setActiveConversationId(id);
    setSidebarRefreshKey((k) => k + 1);
  }, []);

  return (
    <>
      <TopBar title="Agent Planner">
        <Button variant="ghost" size="sm" onClick={() => navigate('/agents')}>
          <ArrowLeft size={14} /> Back to Agents
        </Button>
      </TopBar>

      <div className="flex-1 flex overflow-hidden">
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
          <div className="overflow-y-auto p-6" style={{ height: `${splitPercent}%` }}>
            <AgentConfigTabs
              name={name}
              description={description}
              config={config}
              onNameChange={setName}
              onDescriptionChange={setDescription}
              onConfigChange={setConfig}
              onSave={handleSave}
              saving={saving}
              saveError={saveError}
              promptFilled={promptFilled}
            />
          </div>

          <div
            onMouseDown={handleMouseDown}
            className={`h-2 flex items-center justify-center cursor-row-resize shrink-0 transition-colors
              ${dragging ? 'bg-spotify-green/30' : 'bg-spotify-gray hover:bg-spotify-gray/80'}`}
          />

          <div className="overflow-hidden p-4 pt-2" style={{ height: `${100 - splitPercent}%` }}>
            <AgentPlannerChatPanel
              initialIntent={!activeConversationId ? plannerIntent : undefined}
              conversationId={activeConversationId}
              onConversationCreated={handleConversationCreated}
              onUsePrompt={handleUsePrompt}
            />
          </div>
        </div>
      </div>

      <Modal open={!!promptToConfirm} onClose={() => setPromptToConfirm(null)} title="Replace the prompt?">
        <div className="space-y-4">
          <p className="text-sm text-spotify-silver">
            The Prompt tab already holds text of your own. This answer takes its place, and the old text cannot be brought back.
          </p>
          <div className="flex justify-end gap-3 pt-2">
            <Button variant="secondary" onClick={() => setPromptToConfirm(null)}>Cancel</Button>
            <Button onClick={() => promptToConfirm && fillPrompt(promptToConfirm)}>Replace</Button>
          </div>
        </div>
      </Modal>
    </>
  );
}
