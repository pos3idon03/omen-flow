import { useState, useEffect, useMemo, useRef } from 'react';
import Input from '../shared/Input';
import TextArea from '../shared/TextArea';
import Select from '../shared/Select';
import Button from '../shared/Button';
import LLMConfigModal from '../modals/LLMConfigModal';
import SkillApprovalModal from '../modals/SkillApprovalModal';
import ApprovalChannelConfig from '../shared/ApprovalChannelConfig';
import type {
  NodeType,
  NodeResponse,
  PromptConfig,
  InlineLLMConfig,
  ToolInstanceConfig,
  SkillApprovalConfig,
  NotificationChannel,
  ExecutionMode,
  PlanExecuteConfig,
  CrewConfig,
  CrewMember,
  DebateConfig,
  Perspective,
  DeepAgentConfig,
} from '../../types/node';
import {
  NODE_TYPE_LABELS,
  CONTROL_FLOW_TYPES,
  STRATEGY_LABELS,
} from '../../types/node';
import { isFieldVisible } from '../../utils/executionModeFields';
import { getDefaultConfig, getSupervisorDefaultPrompt, CLARIFIER_DEFAULT_PROMPT } from '../../utils/nodeDefaults';
import { useToolStore } from '../../stores/toolStore';
import { usePromptStore } from '../../stores/promptStore';
import { useRAGStore } from '../../stores/ragStore';
import { useChannelStore } from '../../stores/channelStore';
import { useTemplateStore } from '../../stores/templateStore';
import { useLLMStore } from '../../stores/llmStore';
import { useUIStore } from '../../stores/uiStore';
import { useToolAuthStatus } from '../../hooks/useToolAuthStatus';
import {
  Cpu, Wrench, Settings2, BookOpen, Shield, AlertTriangle,
  Plus, Trash2, Users, FileSpreadsheet, ChevronDown, Save, Database,
} from 'lucide-react';
import { TOOL_CATEGORIES, ALL_CATEGORIZED_TOOLS } from '../../types/tool';
import type { ToolResponse } from '../../types/tool';
import BrandIcon from '../shared/BrandIcon';

const TOOLS_WITH_CONFIG = new Set(['nango_telegram_toolkit', 'nango_outlook_toolkit']);
const LIBRARY_SOURCES = new Set(['google_search', 'google_maps', 'url_context', 'code_execution']);

const PROMPT_SUMMARY_LABELS: Record<string, Partial<Record<string, string>>> = {
  agent: { role: 'Role', task: 'Execution Protocol (SOP)', constraints: 'Constraints' },
  supervisor: { role: 'Role', task: 'Operating Principles', constraints: 'Constraints', examples: 'Planning Examples' },
  human: { role: 'Role', task: 'Operating Protocol', constraints: 'Constraints' },
};

function getPromptSummaryLabel(nodeType: string, field: string): string {
  return PROMPT_SUMMARY_LABELS[nodeType]?.[field] ?? { role: 'Role', task: 'Execution Protocol (SOP)', constraints: 'Constraints' }[field] ?? field;
}

const NODE_TYPES_WITH_LLM: NodeType[] = ['agent', 'supervisor', 'human'];
const NODE_TYPES_WITH_PROMPT: NodeType[] = ['agent', 'supervisor', 'human'];
const SYSTEM_AUTO_TYPES: ReadonlySet<NodeType> = new Set(['transformer', 'trigger']);

type TabKey = 'general' | 'llm' | 'prompt' | 'skills' | 'knowledge' | 'templates' | 'config';

export interface WorkflowNodeConfigTabsProps {
  mode: 'create' | 'edit';
  nodeType: NodeType;
  name: string;
  description: string;
  config: Record<string, unknown>;
  departmentId?: string;
  workflowName?: string;
  workflowNodes?: NodeResponse[];
  onNodeTypeChange?: (nt: NodeType) => void;
  onNameChange: (name: string) => void;
  onDescriptionChange: (desc: string) => void;
  onConfigChange: (config: Record<string, unknown>) => void;
  onDepartmentChange?: (id: string) => void;
  onSave: () => void;
  onCancel?: () => void;
  saving: boolean;
}

export default function WorkflowNodeConfigTabs({
  mode,
  nodeType,
  name,
  description,
  config,
  workflowName,
  workflowNodes,
  onNodeTypeChange,
  onNameChange,
  onDescriptionChange,
  onConfigChange,
  onSave,
  onCancel,
  saving,
}: WorkflowNodeConfigTabsProps) {
  const tools = useToolStore((s) => s.tools);
  const fetchTools = useToolStore((s) => s.fetchTools);
  const libraryPrompts = usePromptStore((s) => s.prompts);
  const fetchPrompts = usePromptStore((s) => s.fetchPrompts);
  const createPromptInLibrary = usePromptStore((s) => s.createPrompt);
  const updatePromptInLibrary = usePromptStore((s) => s.updatePrompt);
  const ragStores = useRAGStore((s) => s.stores);
  const allRagStores = useRAGStore((s) => s.allStores);
  const fetchRAGStores = useRAGStore((s) => s.fetchStores);
  const fetchAllRAGStores = useRAGStore((s) => s.fetchAllStores);

  const channels = useChannelStore((s) => s.channels);
  const fetchChannels = useChannelStore((s) => s.fetchChannels);
  const docTemplates = useTemplateStore((s) => s.templates);
  const fetchTemplates = useTemplateStore((s) => s.fetchTemplates);
  const llmConfigs = useLLMStore((s) => s.configs);
  const fetchLLMConfigs = useLLMStore((s) => s.fetchConfigs);
  const addToast = useUIStore((s) => s.addToast);
  const { isToolAuthorized } = useToolAuthStatus();

  const [tab, setTab] = useState<TabKey>('general');
  const [llmModalOpen, setLlmModalOpen] = useState(false);
  const [skillApprovalToolId, setSkillApprovalToolId] = useState<string | null>(null);
  const [saveToLibrary, setSaveToLibrary] = useState(false);
  const [promptName, setPromptName] = useState('');
  const [collapsedSkillSections, setCollapsedSkillSections] = useState<Set<string>>(
    () => new Set([...TOOL_CATEGORIES.map((c) => c.key), 'custom']),
  );

  useEffect(() => {
    fetchTools();
    fetchPrompts();
    fetchRAGStores();
    fetchAllRAGStores();
    fetchChannels();
    fetchTemplates();
    fetchLLMConfigs();
  }, [fetchTools, fetchPrompts, fetchRAGStores, fetchAllRAGStores, fetchChannels, fetchTemplates, fetchLLMConfigs]);

  const currentMode = (config.execution_mode || 'solo') as ExecutionMode;

  const updateConfig = (key: string, value: unknown) => {
    onConfigChange({ ...config, [key]: value });
  };

  const uidBackfilled = useRef(false);
  useEffect(() => {
    if (uidBackfilled.current) return;
    const crew = config.crew_config as CrewConfig | undefined;
    const debate = config.debate_config as DebateConfig | undefined;
    const needsCrewUids = crew?.members?.some((m) => !m._uid);
    const needsDebateUids = debate?.perspectives?.some((p) => !p._uid);
    if (needsCrewUids || needsDebateUids) {
      const next = { ...config };
      if (needsCrewUids && crew) {
        next.crew_config = { ...crew, members: crew.members.map((m) => m._uid ? m : { ...m, _uid: crypto.randomUUID() }) };
      }
      if (needsDebateUids && debate) {
        next.debate_config = { ...debate, perspectives: debate.perspectives.map((p) => p._uid ? p : { ...p, _uid: crypto.randomUUID() }) };
      }
      uidBackfilled.current = true;
      onConfigChange(next);
    }
  }, [config, onConfigChange]);

  const updatePromptField = (field: keyof PromptConfig, value: string) => {
    const prev = (config.prompt as PromptConfig) || {};
    onConfigChange({ ...config, prompt: { ...prev, [field]: value } });
  };

  const handleSaveWithLibrary = async () => {
    if (saveToLibrary && promptName.trim()) {
      const prompt = (config.prompt as PromptConfig) || {};
      const existingId = config.prompt_id as string | undefined;
      try {
        if (existingId) {
          await updatePromptInLibrary(existingId, { name: promptName, ...prompt });
          addToast('Prompt library entry updated', 'success');
        } else {
          const created = await createPromptInLibrary({ name: promptName, ...prompt });
          if (created?.id) updateConfig('prompt_id', created.id);
          addToast('Prompt saved to library', 'success');
        }
      } catch {
        addToast('Failed to save prompt to library', 'error');
      }
    }
    onSave();
  };

  const updateToolConfig = (toolId: string, field: keyof ToolInstanceConfig, value: unknown) => {
    const prev = (config.tool_configs as Record<string, ToolInstanceConfig>) || {};
    onConfigChange({
      ...config,
      tool_configs: { ...prev, [toolId]: { ...prev[toolId], [field]: value } },
    });
  };

  const toggleSkillSection = (key: string) => {
    setCollapsedSkillSections((prev) => {
      const next = new Set(prev);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  };

  const groupedSkills = useMemo(() => {
    const bySource = new Map<string, ToolResponse[]>();
    for (const t of tools) {
      const key = t.source_tool?.toLowerCase() ?? '';
      if (!bySource.has(key)) bySource.set(key, []);
      bySource.get(key)!.push(t);
    }
    const sections: { key: string; label: string; tools: ToolResponse[] }[] = [];
    for (const cat of TOOL_CATEGORIES) {
      const catTools = cat.tools.flatMap((st) => bySource.get(st) ?? []);
      if (catTools.length > 0) sections.push({ key: cat.key, label: cat.label, tools: catTools });
    }
    const customTools = tools.filter((t) => !ALL_CATEGORIZED_TOOLS.has(t.source_tool?.toLowerCase() ?? ''));
    if (customTools.length > 0) sections.push({ key: 'custom', label: 'Custom', tools: customTools });
    return sections;
  }, [tools]);

  const embeddingModels = useMemo(
    () => llmConfigs.filter((c) => c.type === 'embedding'),
    [llmConfigs],
  );

  const isTrigger = nodeType === 'trigger';
  const hasLLM = NODE_TYPES_WITH_LLM.includes(nodeType);
  const hasPrompt = NODE_TYPES_WITH_PROMPT.includes(nodeType);
  const hasSkills = nodeType === 'agent';
  const hasKnowledge = nodeType === 'agent';
  const hasTemplates = nodeType === 'agent';

  const tabs = isTrigger
    ? [
        { key: 'general' as TabKey, label: 'General' },
        { key: 'config' as TabKey, label: 'Config' },
      ]
    : [
        { key: 'general' as TabKey, label: 'General' },
        ...(hasLLM ? [{ key: 'llm' as TabKey, label: 'LLM' }] : []),
        ...(hasPrompt ? [{ key: 'prompt' as TabKey, label: 'Prompt' }] : []),
        ...(hasSkills ? [{ key: 'skills' as TabKey, label: 'Skills' }] : []),
        ...(hasKnowledge ? [{ key: 'knowledge' as TabKey, label: 'Knowledge' }] : []),
        ...(hasTemplates ? [{ key: 'templates' as TabKey, label: 'Templates' }] : []),
        { key: 'config' as TabKey, label: 'Config' },
      ];

  return (
    <>
      <div className="flex flex-col h-full">
        <div className="flex gap-2 border-b border-spotify-gray pb-3 mb-4 shrink-0">
          {tabs.map((t) => (
            <button
              key={t.key}
              onClick={() => setTab(t.key)}
              className={`px-3 py-1.5 rounded-full text-xs font-medium transition-colors
                ${tab === t.key ? 'bg-spotify-green text-white' : 'bg-spotify-gray text-spotify-silver hover:text-spotify-white'}`}
            >
              {t.label}
            </button>
          ))}
        </div>

        <div className="flex-1 overflow-y-auto min-h-0">
          {/* --- GENERAL --- */}
          {tab === 'general' && (
            <div className="space-y-4">
              {mode === 'create' && onNodeTypeChange && (
                <Select
                  label="Node Type"
                  value={nodeType}
                  onChange={(e) => onNodeTypeChange(e.target.value as NodeType)}
                  options={Object.entries(NODE_TYPE_LABELS)
                    .filter(([v]) => !CONTROL_FLOW_TYPES.has(v as NodeType) && !SYSTEM_AUTO_TYPES.has(v as NodeType))
                    .map(([v, l]) => ({ value: v, label: l }))}
                />
              )}
              <Input label="Name" placeholder="Node name" value={name} onChange={(e) => onNameChange(e.target.value)} />
              <TextArea label="Description" placeholder="What does this node do?" value={description} onChange={(e) => onDescriptionChange(e.target.value)} rows={2} />
            </div>
          )}

          {/* --- LLM --- */}
          {tab === 'llm' && hasLLM && (
            <div className="space-y-4">
              <div className="flex items-center justify-between">
                <p className="text-sm text-spotify-silver">LLM Configuration</p>
                <Button size="sm" variant="secondary" onClick={() => setLlmModalOpen(true)}>
                  <Cpu size={12} /> {config.llm_config ? 'Change' : 'Select'}
                </Button>
              </div>
              {config.llm_config != null && (
                <div className="bg-spotify-gray rounded-lg p-3 text-sm text-spotify-silver">
                  <p className="flex items-center gap-2">
                    <BrandIcon vendor={String((config.llm_config as InlineLLMConfig).llm?.vendor_name)} size={14} className="shrink-0 opacity-80" />
                    Vendor: {String((config.llm_config as InlineLLMConfig).llm?.vendor_name)}
                  </p>
                  <p>Model: {String((config.llm_config as InlineLLMConfig).llm?.name)}</p>
                  <p>Temperature: {String((config.llm_config as InlineLLMConfig).temperature)}</p>
                  <p>Max Tokens: {String((config.llm_config as InlineLLMConfig).max_tokens)}</p>
                </div>
              )}
            </div>
          )}

          {/* --- PROMPT --- */}
          {tab === 'prompt' && hasPrompt && (() => {
            const prompt = (config.prompt as PromptConfig) || {};
            const linkedId = config.prompt_id as string | undefined;
            return (
              <div className="space-y-4">
                <div className="space-y-3">
                  <div className="flex items-center gap-2">
                    <BookOpen size={14} className="text-spotify-silver" />
                    <p className="text-sm text-spotify-silver">Select from Prompt Library</p>
                  </div>
                  <select
                    value={String(config.prompt_id ?? '')}
                    onChange={(e) => {
                      const id = e.target.value;
                      if (!id) {
                        updateConfig('prompt_id', undefined);
                        setSaveToLibrary(false);
                        return;
                      }
                      const selected = libraryPrompts.find((p) => p.id === id);
                      if (selected) {
                        onConfigChange({
                          ...config,
                          prompt: {
                            role: selected.role,
                            task: selected.task,
                            constraints: selected.constraints,
                            structure: selected.structure,
                            examples: selected.examples || '',
                          },
                          prompt_id: selected.id,
                        });
                        setPromptName(selected.name);
                        setSaveToLibrary(false);
                      }
                    }}
                    className="w-full bg-spotify-darkgray border border-spotify-gray rounded-md px-3 py-2 text-sm text-spotify-white focus:outline-none focus:border-spotify-green"
                  >
                    <option value="">-- None (custom prompt) --</option>
                    {libraryPrompts.map((p) => (
                      <option key={p.id} value={p.id}>{p.name}</option>
                    ))}
                  </select>
                </div>

                {linkedId ? (
                  <div className="flex items-center gap-2 p-2 rounded-lg bg-spotify-green/10 border border-spotify-green/20">
                    <BookOpen size={13} className="text-spotify-green shrink-0" />
                    <p className="text-[11px] text-spotify-green">
                      Linked to library prompt: <strong>{libraryPrompts.find((p) => p.id === linkedId)?.name ?? linkedId}</strong>
                    </p>
                  </div>
                ) : (
                  <div className="space-y-2">
                    <label className="flex items-center gap-2 cursor-pointer">
                      <input
                        type="checkbox"
                        checked={saveToLibrary}
                        onChange={(e) => setSaveToLibrary(e.target.checked)}
                        className="accent-spotify-green"
                      />
                      <span className="text-xs text-spotify-silver">Save to Prompt Library on save</span>
                    </label>
                    {saveToLibrary && (
                      <Input
                        label="Prompt Library Name"
                        placeholder="e.g. Customer Support Agent"
                        value={promptName}
                        onChange={(e) => setPromptName(e.target.value)}
                      />
                    )}
                  </div>
                )}

                <p className="text-sm text-spotify-silver">Prompt Configuration</p>

                <TextArea
                  label={getPromptSummaryLabel(nodeType, 'role')}
                  placeholder="Define the agent's role..."
                  value={prompt.role || ''}
                  onChange={(e) => updatePromptField('role', e.target.value)}
                  rows={4}
                />
                <TextArea
                  label={getPromptSummaryLabel(nodeType, 'task')}
                  placeholder="Describe the task or execution protocol..."
                  value={prompt.task || ''}
                  onChange={(e) => updatePromptField('task', e.target.value)}
                  rows={20}
                />
                <TextArea
                  label="Constraints"
                  placeholder="Specify any constraints or limitations..."
                  value={prompt.constraints || ''}
                  onChange={(e) => updatePromptField('constraints', e.target.value)}
                  rows={10}
                />
                <TextArea
                  label="Output Structure"
                  placeholder="Define the expected output format..."
                  value={prompt.structure || ''}
                  onChange={(e) => updatePromptField('structure', e.target.value)}
                  rows={10}
                />
                {nodeType === 'supervisor' && (
                  <TextArea
                    label={getPromptSummaryLabel(nodeType, 'examples')}
                    placeholder="Provide example plans showing expected agent pipelines for representative queries..."
                    value={prompt.examples || ''}
                    onChange={(e) => updatePromptField('examples', e.target.value)}
                    rows={12}
                  />
                )}
              </div>
            );
          })()}

          {/* --- SKILLS --- */}
          {tab === 'skills' && hasSkills && (
            <div className="space-y-4">
              <div className="flex items-center gap-2 mb-2">
                <Wrench size={14} className="text-spotify-silver" />
                <p className="text-sm text-spotify-silver">Select tools for this agent</p>
              </div>
              {(() => {
                const skills = (config.skills as string[]) || [];
                const hasLibraryTool = tools.some(
                  (t) => skills.includes(t.id) && LIBRARY_SOURCES.has(t.source_tool),
                );
                return hasLibraryTool ? (
                  <>
                    <div className="flex items-center gap-2 p-2 rounded-lg bg-blue-500/10 border border-blue-500/20">
                      <Cpu size={13} className="text-blue-400 shrink-0" />
                      <p className="text-[11px] text-blue-400">
                        Library tools require a Gemini model. The agent will automatically use ChatGoogleGenerativeAI at runtime.
                      </p>
                    </div>
                    <div className="flex items-center gap-2 p-2 rounded-lg bg-orange-500/10 border border-orange-500/20">
                      <AlertTriangle size={13} className="text-orange-400 shrink-0" />
                      <p className="text-[11px] text-orange-400">
                        Library tools (e.g. Google Search) cannot be combined with function-calling tools in the same request. If both are configured, only function-calling tools will be used.
                      </p>
                    </div>
                  </>
                ) : null;
              })()}
              {tools.length === 0 ? (
                <p className="text-sm text-spotify-lightgray">No tools registered. Create tools in the Tools page.</p>
              ) : (
                <div className="space-y-1">
                  {groupedSkills.map((section) => {
                    const isCollapsed = collapsedSkillSections.has(section.key);
                    const enabledSkills = (config.skills as string[]) || [];
                    const sectionTotal = section.tools.length;
                    const sectionActive = section.tools.filter((t) => isToolAuthorized(t)).length;
                    const sectionEnabled = section.tools.filter((t) => enabledSkills.includes(t.id)).length;
                    return (
                      <div key={section.key} className="rounded-lg overflow-hidden border border-spotify-gray/30">
                        <button
                          type="button"
                          className="w-full flex items-center gap-2 py-2.5 px-4 bg-spotify-gray/60 hover:bg-spotify-gray/70 transition-colors select-none"
                          onClick={() => toggleSkillSection(section.key)}
                          aria-expanded={!isCollapsed}
                          data-testid={`skill-section-header-${section.key}`}
                        >
                          <span
                            className="transition-transform duration-200 inline-flex"
                            style={{ transform: isCollapsed ? 'rotate(-90deg)' : 'rotate(0deg)' }}
                          >
                            <ChevronDown size={16} className="text-spotify-silver" />
                          </span>
                          <span className="text-spotify-white font-semibold text-sm">{section.label}</span>
                          <span className="text-xs text-spotify-lightgray ml-1">
                            {sectionTotal} {sectionTotal === 1 ? 'tool' : 'tools'}
                          </span>
                          <span className="ml-auto flex items-center gap-2 text-xs font-semibold">
                            <span className={sectionActive > 0 ? 'text-purple-400' : 'text-spotify-lightgray'}>
                              Active: {sectionActive}/{sectionTotal}
                            </span>
                            <span className="text-spotify-lightgray">|</span>
                            <span className={sectionEnabled > 0 ? 'text-spotify-green' : 'text-spotify-lightgray'}>
                              Enabled: {sectionEnabled}/{sectionTotal}
                            </span>
                          </span>
                        </button>
                        {!isCollapsed && (
                          <div className="space-y-0">
                            {section.tools.map((tool) => {
                              const skills = (config.skills as string[]) || [];
                              const checked = skills.includes(tool.id);
                              const toolConfigs = (config.tool_configs as Record<string, ToolInstanceConfig>) || {};
                              const toolCfg = toolConfigs[tool.id] || {};
                              const hasPerToolConfig = TOOLS_WITH_CONFIG.has(tool.source_tool);
                              const isLibrary = LIBRARY_SOURCES.has(tool.source_tool);
                              const approvalConfigs = (config.skill_approval_configs as Record<string, SkillApprovalConfig>) || {};
                              const hasGuard = approvalConfigs[tool.id]?.enabled;

                              return (
                                <div key={tool.id} className="border-t border-spotify-gray/20 hover:bg-spotify-gray/20 transition-colors">
                                  <label className="flex items-center gap-3 px-4 py-2 cursor-pointer">
                                    <input
                                      type="checkbox"
                                      checked={checked}
                                      onChange={() => {
                                        const next = checked
                                          ? skills.filter((s) => s !== tool.id)
                                          : [...skills, tool.id];
                                        if (checked) {
                                          const nextConfigs = { ...toolConfigs };
                                          delete nextConfigs[tool.id];
                                          const nextApproval = { ...approvalConfigs };
                                          delete nextApproval[tool.id];
                                          onConfigChange({
                                            ...config,
                                            skills: next,
                                            tool_configs: nextConfigs,
                                            skill_approval_configs: nextApproval,
                                          });
                                        } else {
                                          updateConfig('skills', next);
                                        }
                                      }}
                                      className="accent-spotify-green"
                                    />
                                    <div className="flex-1 min-w-0">
                                      <div className="flex items-center gap-2">
                                        <BrandIcon name={tool.source_tool || tool.name} size={14} className="shrink-0 opacity-80" />
                                        <p className="text-sm text-spotify-white">{tool.name}</p>
                                        {isLibrary && (
                                          <span className="px-1.5 py-0.5 rounded text-[9px] font-medium bg-blue-500/15 text-blue-400 border border-blue-500/30">
                                            Gemini
                                          </span>
                                        )}
                                        {hasGuard && (
                                          <span className="px-1.5 py-0.5 rounded text-[9px] font-medium bg-amber-500/15 text-amber-400 border border-amber-500/30">
                                            Guard
                                          </span>
                                        )}
                                      </div>
                                      <p className="text-[10px] text-spotify-lightgray truncate">{tool.description}</p>
                                    </div>
                                    {checked && (
                                      <button
                                        type="button"
                                        onClick={(e) => { e.preventDefault(); e.stopPropagation(); setSkillApprovalToolId(tool.id); }}
                                        className={`p-1 rounded transition-colors shrink-0 ${hasGuard ? 'text-amber-400 hover:text-amber-300' : 'text-spotify-silver hover:text-spotify-white'}`}
                                        title="Configure guard approval"
                                      >
                                        <Shield size={13} />
                                      </button>
                                    )}
                                    {checked && hasPerToolConfig && (
                                      <Settings2 size={13} className="text-spotify-silver shrink-0" />
                                    )}
                                  </label>

                                  {checked && hasPerToolConfig && (
                                    <div className="mx-4 mb-2 p-3 rounded-lg bg-spotify-gray/40 space-y-3">
                                      {tool.source_tool === 'nango_telegram_toolkit' && (
                                        <Input
                                          label="Telegram Recipients (chat ID or @username)"
                                          placeholder="@my_bot, +1234567890, chat_id"
                                          value={(toolCfg.recipients || []).join(', ')}
                                          onChange={(e) =>
                                            updateToolConfig(
                                              tool.id,
                                              'recipients',
                                              e.target.value.split(',').map((s) => s.trim()).filter(Boolean),
                                            )
                                          }
                                        />
                                      )}
                                      {tool.source_tool === 'nango_outlook_toolkit' && (
                                        <Input
                                          label="Recipients (comma-separated emails)"
                                          placeholder="user@example.com, other@example.com"
                                          value={(toolCfg.recipients || []).join(', ')}
                                          onChange={(e) =>
                                            updateToolConfig(
                                              tool.id,
                                              'recipients',
                                              e.target.value.split(',').map((s) => s.trim()).filter(Boolean),
                                            )
                                          }
                                        />
                                      )}
                                    </div>
                                  )}
                                </div>
                              );
                            })}
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
          )}

          {/* --- KNOWLEDGE (RAG) --- */}
          {tab === 'knowledge' && hasKnowledge && (() => {
            const ragCfg = (config.rag_config as { rag_store_id?: string; top_k?: number; use_graph?: boolean; use_vector?: boolean } | undefined) || {};
            const selectedStoreId = ragCfg.rag_store_id || '';
            const topK = ragCfg.top_k ?? 5;
            const useGraph = ragCfg.use_graph !== false;
            const useVector = ragCfg.use_vector !== false;

            const updateRag = (updates: Partial<typeof ragCfg>) => {
              const next = { ...ragCfg, ...updates };
              if (next.rag_store_id) {
                onConfigChange({ ...config, rag_config: next });
              } else {
                const { rag_config: _, ...rest } = config;
                onConfigChange(rest);
              }
            };

            return (
              <div className="space-y-4">
                <div className="flex items-center gap-2 mb-2">
                  <Database size={14} className="text-spotify-silver" />
                  <p className="text-sm text-spotify-silver">Connect a Knowledge Graph to this agent</p>
                </div>
                <Select
                  label="Knowledge Graph Store"
                  value={selectedStoreId}
                  onChange={(e) => updateRag({
                    rag_store_id: e.target.value || undefined,
                    top_k: topK,
                    use_graph: useGraph,
                    use_vector: useVector,
                  })}
                  options={[
                    { value: '', label: '-- None --' },
                    ...ragStores.map((s) => ({
                      value: s.id,
                      label: `${s.name} (${s.status})`,
                    })),
                  ]}
                />
                {ragStores.length === 0 && (
                  <p className="text-xs text-spotify-lightgray">
                    No knowledge graphs available. Create one in the Knowledge Graphs page.
                  </p>
                )}
                {selectedStoreId && (
                  <>
                    <Input
                      label="Top K Results"
                      type="number"
                      placeholder="5"
                      value={String(topK)}
                      onChange={(e) => updateRag({ top_k: Math.max(1, parseInt(e.target.value) || 5) })}
                    />
                    <label className="flex items-center gap-3 p-2">
                      <input
                        type="checkbox"
                        checked={useGraph}
                        onChange={(e) => updateRag({ use_graph: e.target.checked })}
                        className="accent-spotify-green"
                      />
                      <span className="text-sm text-spotify-silver">Use Graph Traversal</span>
                    </label>
                    <label className="flex items-center gap-3 p-2">
                      <input
                        type="checkbox"
                        checked={useVector}
                        onChange={(e) => updateRag({ use_vector: e.target.checked })}
                        className="accent-spotify-green"
                      />
                      <span className="text-sm text-spotify-silver">Use Vector Similarity</span>
                    </label>
                  </>
                )}
              </div>
            );
          })()}

          {/* --- TEMPLATES --- */}
          {tab === 'templates' && hasTemplates && (
            <div className="space-y-4">
              <div className="flex items-center gap-2 mb-2">
                <FileSpreadsheet size={14} className="text-spotify-silver" />
                <p className="text-sm text-spotify-silver">Select document templates for this agent</p>
              </div>
              {docTemplates.length === 0 ? (
                <p className="text-sm text-spotify-lightgray">No templates available. Upload templates in the Settings page.</p>
              ) : (
                <div className="space-y-2">
                  {docTemplates.map((tmpl) => {
                    const templateIds = (config.template_ids as string[]) || [];
                    const checked = templateIds.includes(tmpl.id);
                    const catColors: Record<string, string> = {
                      presentation: 'bg-blue-500/15 text-blue-400 border-blue-500/30',
                      newsletter: 'bg-purple-500/15 text-purple-400 border-purple-500/30',
                      spreadsheet: 'bg-emerald-500/15 text-emerald-400 border-emerald-500/30',
                      report: 'bg-amber-500/15 text-amber-400 border-amber-500/30',
                      other: 'bg-gray-500/15 text-gray-400 border-gray-500/30',
                    };
                    return (
                      <div key={tmpl.id} className="rounded-lg border border-transparent hover:border-spotify-gray/40">
                        <label className="flex items-center gap-3 p-2 cursor-pointer">
                          <input
                            type="checkbox"
                            checked={checked}
                            onChange={() => {
                              const next = checked
                                ? templateIds.filter((id) => id !== tmpl.id)
                                : [...templateIds, tmpl.id];
                              updateConfig('template_ids', next);
                            }}
                            className="accent-spotify-green"
                          />
                          <div className="flex-1 min-w-0">
                            <div className="flex items-center gap-2">
                              <p className="text-sm text-spotify-white">{tmpl.name}</p>
                              <span className={`px-1.5 py-0.5 rounded text-[9px] font-medium border ${catColors[tmpl.category] || catColors.other}`}>
                                {tmpl.category}
                              </span>
                              <span className="text-[10px] text-spotify-lightgray uppercase">.{tmpl.file_type}</span>
                            </div>
                            {tmpl.description && (
                              <p className="text-[10px] text-spotify-lightgray truncate">{tmpl.description}</p>
                            )}
                          </div>
                        </label>
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
          )}

          {/* --- CONFIG --- */}
          {tab === 'config' && (
            <div className="space-y-4">
              {nodeType === 'agent' && (
                <>
                  <div>
                    <Select
                      label="Execution Mode"
                      value={String(config.execution_mode || 'solo')}
                      onChange={(e) => {
                        const mode = e.target.value as ExecutionMode;
                        const next: Record<string, unknown> = {
                          ...config,
                          execution_mode: mode,
                          plan_config: mode === 'plan_execute' ? config.plan_config : undefined,
                          crew_config: mode === 'crew' ? config.crew_config : undefined,
                          debate_config: mode === 'debate' ? config.debate_config : undefined,
                          deep_agent_config: mode === 'deep_agent' ? config.deep_agent_config : undefined,
                        };
                        if (mode === 'crew' && !(config.crew_config as CrewConfig | undefined)?.members?.length) {
                          next.crew_config = { members: [], delegation: 'deny', max_rounds: 5 } satisfies CrewConfig;
                        }
                        if (mode === 'debate' && !(config.debate_config as DebateConfig | undefined)?.perspectives?.length) {
                          next.debate_config = { perspectives: [], max_rounds: 3, consensus_strategy: 'synthesis' } satisfies DebateConfig;
                        }
                        if (mode === 'deep_agent' && !(config.deep_agent_config as DeepAgentConfig | undefined)) {
                          next.deep_agent_config = { enable_subagents: true, enable_filesystem: true, max_subagent_depth: 2, enable_memory: true, enable_skills: false, backend_type: 'state', interrupt_tools: [] } satisfies DeepAgentConfig;
                        }
                        onConfigChange(next);
                      }}
                      options={[
                        { value: 'solo', label: 'Solo Agent' },
                        { value: 'plan_execute', label: 'Plan & Execute' },
                        { value: 'crew', label: 'Team (Crew)' },
                        { value: 'debate', label: 'Debate / Consensus' },
                        { value: 'deep_agent', label: 'Deep Agent (Planning + Subagents)' },
                      ]}
                    />
                    <p className="text-[10px] text-spotify-lightgray mt-1">
                      {String(config.execution_mode || 'solo') === 'plan_execute'
                        ? 'Agent creates a step-by-step plan first, then executes each step with tools.'
                        : String(config.execution_mode || 'solo') === 'crew'
                          ? 'A team of specialized roles collaborates via an internal supervisor to solve the task.'
                          : String(config.execution_mode || 'solo') === 'debate'
                            ? 'Multiple perspectives argue for/against a position across rounds and converge on an answer.'
                            : String(config.execution_mode || 'solo') === 'deep_agent'
                              ? 'Autonomous agent with built-in planning, virtual file tools, and subagent delegation for complex multi-step tasks.'
                              : 'Standard tool-use loop — the agent calls tools iteratively until it produces a final answer.'}
                    </p>
                  </div>
                  {String(config.execution_mode || 'solo') === 'plan_execute' && (
                    <Input
                      label="Max Plan Steps"
                      type="number"
                      placeholder="10"
                      value={String((config.plan_config as PlanExecuteConfig | undefined)?.max_plan_steps ?? 10)}
                      onChange={(e) => {
                        const prev = (config.plan_config as PlanExecuteConfig) || {};
                        updateConfig('plan_config', { ...prev, max_plan_steps: Math.max(1, parseInt(e.target.value) || 10) });
                      }}
                    />
                  )}
                  {String(config.execution_mode || 'solo') === 'crew' && (() => {
                    const crewCfg = (config.crew_config as CrewConfig | undefined) || { members: [], delegation: 'deny', max_rounds: 5 };
                    const crewMembers = crewCfg.members || [];
                    const agentSkills = (config.skills as string[]) || [];

                    const updateCrewConfig = (updates: Partial<CrewConfig>) => {
                      updateConfig('crew_config', { ...crewCfg, ...updates });
                    };
                    const updateMember = (idx: number, updates: Partial<CrewMember>) => {
                      const next = [...crewMembers];
                      next[idx] = { ...next[idx], ...updates };
                      updateCrewConfig({ members: next });
                    };
                    const addMember = () => {
                      updateCrewConfig({ members: [...crewMembers, { _uid: crypto.randomUUID(), name: '', role: '', tools: [] }] });
                    };
                    const removeMember = (idx: number) => {
                      updateCrewConfig({ members: crewMembers.filter((_, i) => i !== idx) });
                    };

                    return (
                      <div className="space-y-4">
                        <div className="flex items-center justify-between">
                          <label className="text-xs font-medium text-spotify-white flex items-center gap-1.5">
                            <Users size={13} />
                            Team Members ({crewMembers.length})
                          </label>
                          <button
                            type="button"
                            onClick={addMember}
                            className="flex items-center gap-1 px-2 py-1 text-[11px] rounded bg-spotify-green/15 text-spotify-green hover:bg-spotify-green/25 transition-colors"
                          >
                            <Plus size={12} /> Add Member
                          </button>
                        </div>
                        {crewMembers.length === 0 && (
                          <p className="text-[11px] text-spotify-lightgray italic">No team members yet. Add at least one member to use crew mode.</p>
                        )}
                        {crewMembers.map((member, idx) => {
                          const memberToolIds = new Set(member.tools || []);
                          const availableTools = tools.filter((t) => agentSkills.includes(t.id));
                          return (
                            <div key={member._uid ?? `member-${idx}`} className="p-3 rounded-lg border border-spotify-gray/40 bg-spotify-gray/20 space-y-2">
                              <div className="flex items-center justify-between">
                                <span className="text-[11px] font-medium text-spotify-silver">Member {idx + 1}</span>
                                <button
                                  type="button"
                                  onClick={() => removeMember(idx)}
                                  className="p-1 rounded text-spotify-silver hover:text-red-400 transition-colors"
                                  title="Remove member"
                                >
                                  <Trash2 size={13} />
                                </button>
                              </div>
                              <Input label="Name" placeholder="e.g. Researcher" value={member.name} onChange={(e) => updateMember(idx, { name: e.target.value })} />
                              <TextArea label="Role" placeholder="Describe this member's expertise and responsibilities..." value={member.role} onChange={(e) => updateMember(idx, { role: e.target.value })} rows={2} />
                              {availableTools.length > 0 && (
                                <div>
                                  <label className="text-[11px] font-medium text-spotify-silver mb-1 block">Tool Subset</label>
                                  <div className="flex flex-wrap gap-1.5">
                                    {availableTools.map((tool) => {
                                      const selected = memberToolIds.has(tool.id);
                                      return (
                                        <button
                                          key={tool.id}
                                          type="button"
                                          onClick={() => {
                                            const nextTools = selected
                                              ? (member.tools || []).filter((t) => t !== tool.id)
                                              : [...(member.tools || []), tool.id];
                                            updateMember(idx, { tools: nextTools });
                                          }}
                                          className={`inline-flex items-center gap-1.5 px-2 py-0.5 rounded text-[10px] border transition-colors ${
                                            selected
                                              ? 'bg-spotify-green/20 text-spotify-green border-spotify-green/40'
                                              : 'bg-spotify-gray/30 text-spotify-silver border-spotify-gray/40 hover:border-spotify-silver/40'
                                          }`}
                                        >
                                          <BrandIcon name={tool.source_tool || tool.name} size={10} className="shrink-0 opacity-80" />
                                          {tool.name}
                                        </button>
                                      );
                                    })}
                                  </div>
                                  <p className="text-[9px] text-spotify-lightgray mt-1">
                                    {memberToolIds.size === 0
                                      ? 'No tools selected — member will have access to all agent tools.'
                                      : `${memberToolIds.size} tool(s) selected`}
                                  </p>
                                </div>
                              )}
                            </div>
                          );
                        })}
                        <Select
                          label="Delegation"
                          value={crewCfg.delegation || 'deny'}
                          onChange={(e) => updateCrewConfig({ delegation: e.target.value as 'allow' | 'deny' })}
                          options={[
                            { value: 'deny', label: 'Deny — members work independently' },
                            { value: 'allow', label: 'Allow — members can request help from each other' },
                          ]}
                        />
                        <Input
                          label="Max Rounds"
                          type="number"
                          placeholder="5"
                          value={String(crewCfg.max_rounds ?? 5)}
                          onChange={(e) => updateCrewConfig({ max_rounds: Math.max(1, parseInt(e.target.value) || 5) })}
                        />
                      </div>
                    );
                  })()}
                  {String(config.execution_mode || 'solo') === 'debate' && (() => {
                    const debateCfg = (config.debate_config as DebateConfig | undefined) || { perspectives: [], max_rounds: 3, consensus_strategy: 'synthesis' as const };
                    const perspectives = debateCfg.perspectives || [];

                    const updateDebateConfig = (updates: Partial<DebateConfig>) => {
                      updateConfig('debate_config', { ...debateCfg, ...updates });
                    };
                    const updatePerspective = (idx: number, updates: Partial<Perspective>) => {
                      const next = [...perspectives];
                      next[idx] = { ...next[idx], ...updates };
                      updateDebateConfig({ perspectives: next });
                    };
                    const addPerspective = () => {
                      updateDebateConfig({ perspectives: [...perspectives, { _uid: crypto.randomUUID(), name: '', stance: '' }] });
                    };
                    const removePerspective = (idx: number) => {
                      updateDebateConfig({ perspectives: perspectives.filter((_, i) => i !== idx) });
                    };

                    return (
                      <div className="space-y-4">
                        <div className="flex items-center justify-between">
                          <label className="text-xs font-medium text-spotify-white flex items-center gap-1.5">
                            <Users size={13} />
                            Perspectives ({perspectives.length})
                          </label>
                          <button
                            type="button"
                            onClick={addPerspective}
                            className="flex items-center gap-1 px-2 py-1 text-[11px] rounded bg-spotify-green/15 text-spotify-green hover:bg-spotify-green/25 transition-colors"
                          >
                            <Plus size={12} /> Add Perspective
                          </button>
                        </div>
                        {perspectives.length === 0 && (
                          <p className="text-[11px] text-spotify-lightgray italic">No perspectives yet. Add at least two perspectives to use debate mode.</p>
                        )}
                        {perspectives.map((perspective, idx) => (
                          <div key={perspective._uid ?? `perspective-${idx}`} className="p-3 rounded-lg border border-spotify-gray/40 bg-spotify-gray/20 space-y-2">
                            <div className="flex items-center justify-between">
                              <span className="text-[11px] font-medium text-spotify-silver">Perspective {idx + 1}</span>
                              <button
                                type="button"
                                onClick={() => removePerspective(idx)}
                                className="p-1 rounded text-spotify-silver hover:text-red-400 transition-colors"
                                title="Remove perspective"
                              >
                                <Trash2 size={13} />
                              </button>
                            </div>
                            <Input label="Name" placeholder="e.g. Optimist" value={perspective.name} onChange={(e) => updatePerspective(idx, { name: e.target.value })} />
                            <TextArea label="Stance" placeholder="Describe this perspective's position or viewpoint..." value={perspective.stance} onChange={(e) => updatePerspective(idx, { stance: e.target.value })} rows={2} />
                          </div>
                        ))}
                        <Select
                          label="Consensus Strategy"
                          value={debateCfg.consensus_strategy || 'synthesis'}
                          onChange={(e) => updateDebateConfig({ consensus_strategy: e.target.value as DebateConfig['consensus_strategy'] })}
                          options={[
                            { value: 'synthesis', label: 'Synthesis — merge all perspectives into a balanced answer' },
                            { value: 'majority', label: 'Majority — adopt the most-agreed-upon position' },
                            { value: 'strongest', label: 'Strongest — pick the best-argued perspective' },
                          ]}
                        />
                        <Input
                          label="Max Rounds"
                          type="number"
                          placeholder="3"
                          value={String(debateCfg.max_rounds ?? 3)}
                          onChange={(e) => updateDebateConfig({ max_rounds: Math.max(1, parseInt(e.target.value) || 3) })}
                        />
                      </div>
                    );
                  })()}
                  {String(config.execution_mode || 'solo') === 'deep_agent' && (() => {
                    const deepCfg = (config.deep_agent_config as DeepAgentConfig | undefined) || {
                      enable_subagents: true,
                      enable_filesystem: true,
                      max_subagent_depth: 2,
                    };
                    const updateDeepConfig = (updates: Partial<DeepAgentConfig>) => {
                      updateConfig('deep_agent_config', { ...deepCfg, ...updates });
                    };
                    const toolNames = Object.keys(config.tool_configs || {});
                    return (
                      <div className="space-y-3">
                        <label className="flex items-center gap-3 p-2 rounded-lg hover:bg-spotify-gray/30 cursor-pointer">
                          <input
                            type="checkbox"
                            checked={deepCfg.enable_subagents !== false}
                            onChange={(e) => updateDeepConfig({ enable_subagents: e.target.checked })}
                            className="accent-spotify-green"
                          />
                          <div>
                            <span className="text-sm font-medium text-spotify-white">Enable Subagents</span>
                            <p className="text-[10px] text-spotify-lightgray mt-0.5">
                              Allow delegation of focused subtasks to isolated subagents.
                            </p>
                          </div>
                        </label>
                        <label className="flex items-center gap-3 p-2 rounded-lg hover:bg-spotify-gray/30 cursor-pointer">
                          <input
                            type="checkbox"
                            checked={deepCfg.enable_filesystem !== false}
                            onChange={(e) => updateDeepConfig({ enable_filesystem: e.target.checked })}
                            className="accent-spotify-green"
                          />
                          <div>
                            <span className="text-sm font-medium text-spotify-white">Enable Filesystem Tools</span>
                            <p className="text-[10px] text-spotify-lightgray mt-0.5">
                              Let the deep agent use virtual file operations for context management.
                            </p>
                          </div>
                        </label>
                        <label className="flex items-center gap-3 p-2 rounded-lg hover:bg-spotify-gray/30 cursor-pointer">
                          <input
                            type="checkbox"
                            checked={deepCfg.enable_memory !== false}
                            onChange={(e) => updateDeepConfig({ enable_memory: e.target.checked })}
                            className="accent-spotify-green"
                          />
                          <div>
                            <span className="text-sm font-medium text-spotify-white">Enable Memory</span>
                            <p className="text-[10px] text-spotify-lightgray mt-0.5">
                              Inject cross-run memories into the agent&apos;s virtual filesystem for learning from past runs.
                            </p>
                          </div>
                        </label>
                        <label className="flex items-center gap-3 p-2 rounded-lg hover:bg-spotify-gray/30 cursor-pointer">
                          <input
                            type="checkbox"
                            checked={deepCfg.enable_skills === true}
                            onChange={(e) => updateDeepConfig({ enable_skills: e.target.checked })}
                            className="accent-spotify-green"
                          />
                          <div>
                            <span className="text-sm font-medium text-spotify-white">Progressive Skill Loading</span>
                            <p className="text-[10px] text-spotify-lightgray mt-0.5">
                              Load tool instructions on-demand as SDK skills instead of injecting all into the system prompt.
                            </p>
                          </div>
                        </label>
                        <Input
                          label="Max Subagent Depth"
                          type="number"
                          placeholder="2"
                          value={String(deepCfg.max_subagent_depth ?? 2)}
                          onChange={(e) =>
                            updateDeepConfig({
                              max_subagent_depth: Math.max(1, Math.min(5, parseInt(e.target.value, 10) || 2)),
                            })
                          }
                        />
                        <Select
                          label="Filesystem Backend"
                          value={deepCfg.backend_type || 'state'}
                          onChange={(e) => updateDeepConfig({ backend_type: e.target.value as 'state' | 'store' | 'sandbox' })}
                          options={[
                            { value: 'state', label: 'Ephemeral (default)' },
                            { value: 'store', label: 'Persistent Store' },
                            { value: 'sandbox', label: 'Sandbox' },
                          ]}
                        />
                        {toolNames.length > 0 && (
                          <div>
                            <label className="text-sm font-medium text-spotify-white block mb-1">Tools Requiring Approval</label>
                            <p className="text-[10px] text-spotify-lightgray mb-2">Select tools that need human approval before execution (requires checkpoint DB).</p>
                            <div className="flex flex-wrap gap-1.5">
                              {toolNames.map((name) => {
                                const selected = (deepCfg.interrupt_tools || []).includes(name);
                                return (
                                  <button
                                    key={name}
                                    type="button"
                                    onClick={() => {
                                      const current = deepCfg.interrupt_tools || [];
                                      updateDeepConfig({
                                        interrupt_tools: selected
                                          ? current.filter((t) => t !== name)
                                          : [...current, name],
                                      });
                                    }}
                                    className={`px-2 py-0.5 rounded-full text-[11px] border transition-colors ${
                                      selected
                                        ? 'bg-spotify-green/20 border-spotify-green text-spotify-green'
                                        : 'bg-spotify-gray/10 border-spotify-gray/30 text-spotify-lightgray hover:border-spotify-green/50'
                                    }`}
                                  >
                                    {name}
                                  </button>
                                );
                              })}
                            </div>
                          </div>
                        )}
                      </div>
                    );
                  })()}
                  {isFieldVisible(currentMode, 'output_format') && (
                    <Select label="Output Format" value={String(config.output_format || 'text')} onChange={(e) => updateConfig('output_format', e.target.value)} options={[{ value: 'text', label: 'Text' }, { value: 'json', label: 'JSON' }, { value: 'markdown', label: 'Markdown' }]} />
                  )}
                  {isFieldVisible(currentMode, 'capability') && (
                    <Select label="Capability" value={String(config.capability || 'read_only')} onChange={(e) => updateConfig('capability', e.target.value)} options={[{ value: 'read_only', label: 'Read Only' }, { value: 'actionable', label: 'Actionable' }]} />
                  )}
                  {isFieldVisible(currentMode, 'max_iterations') && (
                    <Input label="Max Iterations" type="number" placeholder="10" value={String(config.max_iterations ?? 10)} onChange={(e) => updateConfig('max_iterations', Math.max(1, parseInt(e.target.value) || 10))} />
                  )}
                  {isFieldVisible(currentMode, 'max_tool_rounds') && (
                    <Input label="Max Tool Rounds" type="number" placeholder="30" value={String(config.max_tool_rounds ?? 30)} onChange={(e) => updateConfig('max_tool_rounds', Math.max(1, parseInt(e.target.value) || 30))} />
                  )}
                  {isFieldVisible(currentMode, 'tool_timeout') && (
                    <Input label="Tool Timeout (seconds)" type="number" placeholder="60" value={String(config.tool_timeout ?? 60)} onChange={(e) => updateConfig('tool_timeout', Math.max(5, parseInt(e.target.value) || 60))} />
                  )}
                  {isFieldVisible(currentMode, 'max_tool_result_chars') && (
                    <Input label="Max Tool Result Chars" type="number" placeholder="50000" value={String(config.max_tool_result_chars ?? 50000)} onChange={(e) => updateConfig('max_tool_result_chars', Math.max(1000, parseInt(e.target.value) || 50000))} />
                  )}
                  {isFieldVisible(currentMode, 'max_llm_retries') && (
                    <Input label="Max LLM Retries" type="number" placeholder="3" value={String(config.max_llm_retries ?? 3)} onChange={(e) => updateConfig('max_llm_retries', Math.max(1, parseInt(e.target.value) || 3))} />
                  )}
                  {isFieldVisible(currentMode, 'parallel_tool_calls') && (
                    <label className="flex items-center gap-3 p-2 rounded-lg hover:bg-spotify-gray/30 cursor-pointer">
                      <input
                        type="checkbox"
                        checked={config.parallel_tool_calls !== false}
                        onChange={(e) => updateConfig('parallel_tool_calls', e.target.checked)}
                        className="accent-spotify-green"
                      />
                      <div>
                        <span className="text-sm font-medium text-spotify-white">Parallel Tool Calls</span>
                        <p className="text-[10px] text-spotify-lightgray mt-0.5">
                          Execute multiple tool calls from a single LLM response in parallel. Disable for tools with ordering dependencies.
                        </p>
                      </div>
                    </label>
                  )}
                  {isFieldVisible(currentMode, 'strategy') && (
                    <div>
                      <Select
                        label="Reasoning Strategy"
                        value={String(config.strategy || '')}
                        onChange={(e) => updateConfig('strategy', e.target.value || undefined)}
                        options={[
                          { value: '', label: 'None (default)' },
                          ...Object.entries(STRATEGY_LABELS).map(([k, v]) => ({ value: k, label: v })),
                        ]}
                      />
                      <p className="text-[10px] text-spotify-lightgray mt-1">
                        Appends a reasoning instruction to the system prompt, guiding how the LLM approaches the task.
                      </p>
                    </div>
                  )}
                  {isFieldVisible(currentMode, 'pdf_ocr_mode') && (
                    <div className="pt-3 border-t border-spotify-gray/40">
                      <Select
                        label="PDF Processing"
                        value={String(config.pdf_ocr_mode || 'paddleocr')}
                        onChange={(e) => updateConfig('pdf_ocr_mode', e.target.value)}
                        options={[
                          { value: 'paddleocr', label: 'PaddleOCR' },
                          { value: 'pymupdf', label: 'PyMuPDF' },
                          { value: 'markitdown', label: 'MarkItDown' },
                          { value: 'llm_ocr', label: 'LLM Vision' },
                        ]}
                      />
                      <p className="text-[10px] text-spotify-lightgray mt-1">
                        {String(config.pdf_ocr_mode || 'paddleocr') === 'paddleocr'
                          ? 'PaddleOCR reads the visual layout of the PDF. Best for invoices, scanned documents, and complex layouts.'
                          : String(config.pdf_ocr_mode) === 'markitdown'
                            ? 'MarkItDown converts the entire PDF to Markdown in a single call. Best for text-rich documents where full content is needed at once.'
                            : String(config.pdf_ocr_mode) === 'llm_ocr'
                              ? "Uses the agent's LLM to visually read documents. Best when the LLM supports vision (e.g. GPT-4o, Gemini, Claude)."
                              : 'PyMuPDF extracts embedded text directly. Faster for digital, text-based PDFs with simple layouts.'}
                      </p>
                    </div>
                  )}
                </>
              )}
              {nodeType === 'supervisor' && (
                <div className="space-y-4">
                  <Input
                    label="Max Iterations"
                    type="number"
                    placeholder="10"
                    value={String(config.max_iterations ?? 10)}
                    onChange={(e) => updateConfig('max_iterations', Math.max(1, parseInt(e.target.value) || 10))}
                  />
                  <div>
                    <Select
                      label="Execution Mode"
                      value={config.sequential === true ? 'sequential' : 'auto'}
                      onChange={(e) => updateConfig('sequential', e.target.value === 'sequential')}
                      options={[
                        { value: 'auto', label: 'Auto (dependency-aware parallel)' },
                        { value: 'sequential', label: 'Sequential (one agent at a time)' },
                      ]}
                    />
                    <p className="text-[10px] text-spotify-lightgray mt-1">
                      {config.sequential === true
                        ? 'Forces strict one-at-a-time execution in step order. Useful for debugging.'
                        : 'The supervisor declares dependencies between steps. Steps whose dependencies are satisfied run in parallel automatically.'}
                    </p>
                  </div>
                  <div>
                    <Select
                      label="Reasoning Strategy"
                      value={String(config.strategy || '')}
                      onChange={(e) => updateConfig('strategy', e.target.value || undefined)}
                      options={[
                        { value: '', label: 'None (default)' },
                        ...Object.entries(STRATEGY_LABELS).map(([k, v]) => ({ value: k, label: v })),
                      ]}
                    />
                    <p className="text-[10px] text-spotify-lightgray mt-1">
                      Appends a reasoning instruction to the system prompt, guiding how the LLM approaches the task.
                    </p>
                  </div>
                  <div className="pt-3 border-t border-spotify-gray/40">
                    <label className="flex items-center gap-3 p-2 rounded-lg hover:bg-spotify-gray/30 cursor-pointer">
                      <input
                        type="checkbox"
                        checked={!!(config.gate_config as SkillApprovalConfig | undefined)?.enabled}
                        onChange={(e) => {
                          const prev = (config.gate_config as SkillApprovalConfig | undefined) || { enabled: false };
                          updateConfig('gate_config', { ...prev, enabled: e.target.checked });
                        }}
                        className="accent-spotify-green"
                      />
                      <div>
                        <span className="text-sm text-spotify-white font-medium">Gate: Require approval before finishing</span>
                        <p className="text-[10px] text-spotify-lightgray mt-0.5">
                          The supervisor will request human approval before sending the final output to END.
                        </p>
                      </div>
                    </label>
                    {!!(config.gate_config as SkillApprovalConfig | undefined)?.enabled && (
                      <div className="mt-3 pl-2">
                        <ApprovalChannelConfig
                          value={(config.gate_config as SkillApprovalConfig) || {}}
                          onChange={(updates) => {
                            const prev = (config.gate_config as SkillApprovalConfig) || { enabled: true };
                            updateConfig('gate_config', { ...prev, ...updates });
                          }}
                        />
                      </div>
                    )}
                  </div>
                </div>
              )}
              {nodeType === 'router' && (
                <div className="space-y-4">
                  <Select label="Router Type" value={String(config.router_type || 'rule')} onChange={(e) => updateConfig('router_type', e.target.value)} options={[{ value: 'rule', label: 'Rule-based' }, { value: 'semantic', label: 'Semantic' }, { value: 'classifier', label: 'Classifier' }, { value: 'plan', label: 'Plan — orchestration routing (Supervisor ↔ Agents)' }]} />
                  {String(config.router_type || 'rule') === 'plan' && (
                    <div className="flex items-center gap-2 p-3 rounded-lg bg-purple-500/10 border border-purple-500/20">
                      <p className="text-[11px] text-purple-400">
                        Plan mode routes agent execution based on the Supervisor&apos;s plan. Place this router between a Supervisor and its Agent nodes.
                        The compiler will automatically wire evaluator and final response logic at build time.
                      </p>
                    </div>
                  )}
                  {String(config.router_type || 'rule') === 'rule' && (
                    <div className="space-y-2">
                      <p className="text-sm text-spotify-silver">Rules</p>
                      <p className="text-xs text-spotify-lightgray">When the last message contains the keyword, route to the target node. Route name must match the target node&apos;s graph name (e.g. project_picker for &quot;Project Picker&quot;).</p>
                      {Object.entries((config.rules as Record<string, string>) || {}).map(([routeName, keyword], idx) => (
                        <div key={`rule-${routeName || idx}`} className="flex gap-2 items-center">
                          <div className="flex-1 min-w-0">
                            <Input
                              placeholder="Route (e.g. project_picker)"
                              value={routeName}
                              onChange={(e) => {
                                const rules = { ...(config.rules as Record<string, string>) };
                                delete rules[routeName];
                                rules[e.target.value] = keyword;
                                updateConfig('rules', rules);
                              }}
                            />
                          </div>
                          <div className="flex-1 min-w-0">
                            <Input
                              placeholder="Keyword (e.g. your projects)"
                              value={keyword}
                              onChange={(e) => {
                                const rules = { ...(config.rules as Record<string, string>) };
                                rules[routeName] = e.target.value;
                                updateConfig('rules', rules);
                              }}
                            />
                          </div>
                          <button
                            type="button"
                            onClick={() => {
                              const rules = { ...(config.rules as Record<string, string>) };
                              delete rules[routeName];
                              updateConfig('rules', rules);
                            }}
                            className="text-red-400 hover:text-red-300 text-sm px-2 shrink-0"
                            title="Remove rule"
                          >
                            Remove
                          </button>
                        </div>
                      ))}
                      <Button
                        size="sm"
                        variant="secondary"
                        onClick={() => {
                          const rules = (config.rules as Record<string, string>) || {};
                          const count = Object.keys(rules).length;
                          const newKey = `route_${count + 1}`;
                          updateConfig('rules', { ...rules, [newKey]: '' });
                        }}
                      >
                        + Add Rule
                      </Button>
                    </div>
                  )}
                </div>
              )}
              {nodeType === 'human' && (
                <div className="space-y-3">
                  <div className="flex items-center gap-2 p-2 rounded-lg bg-spotify-gray/30">
                    <p className="text-xs text-spotify-silver">
                      Human nodes pause the workflow to collect user input — clarification, approval decisions, or feedback.
                      Configure the notification channel below.
                    </p>
                  </div>
                  <ApprovalChannelConfig
                    value={{
                      notification_channel: (config.notification_channel as NotificationChannel) || 'approvals_page',
                      slack_channel_id: config.slack_channel_id as string,
                      slack_tool_id: config.slack_tool_id as string,
                      operational_role_id: config.operational_role_id as string,
                    }}
                    onChange={(updates) => {
                      for (const [key, val] of Object.entries(updates)) {
                        updateConfig(key, val);
                      }
                    }}
                  />
                </div>
              )}
              {nodeType === 'transformer' && (
                <Select label="Transform Type" value={String(config.transform_type || 'json')} onChange={(e) => updateConfig('transform_type', e.target.value)} options={[{ value: 'json', label: 'JSON' }, { value: 'list', label: 'List' }, { value: 'markdown', label: 'Markdown' }]} />
              )}
              {nodeType === 'trigger' && (
                <div className="space-y-3">
                  <div>
                    <p className="text-xs text-spotify-lightgray uppercase tracking-wider mb-1">Trigger Service</p>
                    <span className="inline-flex items-center gap-2 text-sm text-amber-400 font-medium bg-amber-500/10 px-3 py-1 rounded-full">
                      {String(config.trigger_service || 'chat').charAt(0).toUpperCase() + String(config.trigger_service || 'chat').slice(1)}
                    </span>
                  </div>
                  <p className="text-xs text-spotify-lightgray">
                    This node marks the workflow as accepting{' '}
                    <strong className="text-spotify-silver">
                      {String(config.trigger_service || 'chat')}
                    </strong>{' '}
                    triggers. Configure bots and email accounts globally in the sidebar Channels section.
                  </p>
                </div>
              )}
              {nodeType === 'rag' && (
                <div className="space-y-4">
                  <Select
                    label="Knowledge Graph Store"
                    value={String(config.rag_store_id || '')}
                    onChange={(e) => updateConfig('rag_store_id', e.target.value)}
                    options={[
                      { value: '', label: '-- Select a RAG store --' },
                      ...allRagStores.map((s) => ({
                        value: s.id,
                        label: `${s.name} (${s.status})`,
                      })),
                    ]}
                  />
                  {allRagStores.length === 0 && (
                    <p className="text-xs text-spotify-lightgray">
                      No knowledge graphs available. Create one in the Knowledge Graphs page.
                    </p>
                  )}
                  <Input
                    label="Top K Results"
                    type="number"
                    placeholder="5"
                    value={String(config.top_k ?? 5)}
                    onChange={(e) => updateConfig('top_k', Math.max(1, parseInt(e.target.value) || 5))}
                  />
                  <label className="flex items-center gap-3 p-2">
                    <input
                      type="checkbox"
                      checked={config.use_graph !== false}
                      onChange={(e) => updateConfig('use_graph', e.target.checked)}
                      className="accent-spotify-green"
                    />
                    <span className="text-sm text-spotify-silver">Use Graph Traversal</span>
                  </label>
                  <label className="flex items-center gap-3 p-2">
                    <input
                      type="checkbox"
                      checked={config.use_vector !== false}
                      onChange={(e) => updateConfig('use_vector', e.target.checked)}
                      className="accent-spotify-green"
                    />
                    <span className="text-sm text-spotify-silver">Use Vector Similarity</span>
                  </label>
                </div>
              )}
              {nodeType === 'document_ingestion' && (
                <div className="space-y-4">
                  <div className="flex items-center gap-2 p-3 rounded-lg bg-purple-500/10 border border-purple-500/20">
                    <p className="text-[11px] text-purple-400">
                      This node pre-processes attached documents (PDF, Excel, Word, PowerPoint, images) into an ephemeral knowledge store.
                      Downstream agents automatically receive a retrieval tool to query only the chunks they need.
                    </p>
                  </div>
                  <div>
                    <Select
                      label="Chunking Strategy"
                      value={String(config.chunking_strategy || 'section')}
                      onChange={(e) => updateConfig('chunking_strategy', e.target.value)}
                      options={[
                        { value: 'section', label: 'Section-aware (recommended)' },
                        { value: 'semantic', label: 'Semantic (sentence-boundary)' },
                        { value: 'fixed', label: 'Fixed Size' },
                      ]}
                    />
                    <p className="text-[10px] text-spotify-lightgray mt-1">
                      {String(config.chunking_strategy || 'section') === 'section'
                        ? 'Splits text on structural boundaries (articles, headers, chapters). Preserves logical sections for better retrieval quality.'
                        : String(config.chunking_strategy) === 'semantic'
                        ? 'Splits text at sentence boundaries, grouping sentences until the chunk size limit. Better for natural language documents.'
                        : 'Splits text into fixed-size character windows with overlap. Works well for most document types. Excel files use sheet-aware splitting automatically.'}
                    </p>
                  </div>
                  <Input
                    label="Chunk Size (characters)"
                    type="number"
                    placeholder="2000"
                    value={String(config.chunk_size ?? 2000)}
                    onChange={(e) => updateConfig('chunk_size', Math.max(100, parseInt(e.target.value) || 2000))}
                  />
                  <p className="text-[10px] text-spotify-lightgray -mt-2">
                    Maximum number of characters per chunk. Smaller chunks yield more precise retrieval but less context per result. Recommended: 500–2000.
                  </p>
                  <Input
                    label="Chunk Overlap (characters)"
                    type="number"
                    placeholder="100"
                    value={String(config.chunk_overlap ?? 100)}
                    onChange={(e) => updateConfig('chunk_overlap', Math.max(0, parseInt(e.target.value) || 100))}
                  />
                  <p className="text-[10px] text-spotify-lightgray -mt-2">
                    Number of characters shared between consecutive chunks to preserve context at boundaries. Set to 0 for no overlap.
                  </p>
                  <Select
                    label="Embedding Model (optional)"
                    value={String(config.embedding_model || '')}
                    onChange={(e) => updateConfig('embedding_model', e.target.value || undefined)}
                    options={[
                      { value: '', label: 'System default' },
                      ...embeddingModels.map((m) => ({
                        value: m.name,
                        label: `${m.vendor_name} — ${m.name}`,
                      })),
                    ]}
                  />
                  <p className="text-[10px] text-spotify-lightgray -mt-2">
                    Override the embedding model for this node. If empty, the system&apos;s default embedding model is used.
                  </p>
                </div>
              )}
            </div>
          )}
        </div>

        {/* Save footer */}
        <div className="flex justify-end gap-3 pt-4 border-t border-spotify-gray mt-4 shrink-0">
          {onCancel && (
            <Button variant="secondary" onClick={onCancel}>Cancel</Button>
          )}
          <Button onClick={handleSaveWithLibrary} disabled={!name.trim() || saving}>
            <Save size={14} />
            {saving ? 'Saving...' : mode === 'create' ? 'Add Node' : 'Save Changes'}
          </Button>
        </div>
      </div>

      {/* Sub-modals */}
      <LLMConfigModal
        open={llmModalOpen}
        onClose={() => setLlmModalOpen(false)}
        current={config.llm_config as InlineLLMConfig | undefined}
        onSelect={(c) => updateConfig('llm_config', c)}
      />
      {skillApprovalToolId && (
        <SkillApprovalModal
          open={!!skillApprovalToolId}
          onClose={() => setSkillApprovalToolId(null)}
          toolName={tools.find((t) => t.id === skillApprovalToolId)?.name || 'Tool'}
          value={
            ((config.skill_approval_configs as Record<string, SkillApprovalConfig>) || {})[skillApprovalToolId]
            || { enabled: false }
          }
          onChange={(updated) => {
            const prev = (config.skill_approval_configs as Record<string, SkillApprovalConfig>) || {};
            updateConfig('skill_approval_configs', { ...prev, [skillApprovalToolId]: updated });
          }}
        />
      )}
    </>
  );
}
