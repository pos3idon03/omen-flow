import { useEffect, useMemo, useState, useRef, useCallback } from 'react';
import { useNavigate } from 'react-router-dom';
import { useToolStore } from '../stores/toolStore';
import { useUIStore } from '../stores/uiStore';
import {
  nangoAuthStart,
  nangoSaveConnection,
  nangoAuthStatus,
  nangoAuthDisconnect,
  runToolPlayground,
} from '../api/tools';
import { useToolAuthStatus } from '../hooks/useToolAuthStatus';
import { uploadAttachment } from '../api/execution';
import TopBar from '../components/layout/TopBar';
import Button from '../components/shared/Button';
import SearchInput from '../components/shared/SearchInput';
import Modal from '../components/shared/Modal';
import Input from '../components/shared/Input';
import TextArea from '../components/shared/TextArea';
import Select from '../components/shared/Select';
import {
  Plus, Edit2, Trash2, Loader2, Zap,
  CheckCircle2, XCircle, Shield, ExternalLink,
  ChevronDown, RefreshCw, BookOpen, FlaskConical, History, Brain,
  Paperclip, X,
} from 'lucide-react';
import type { Attachment } from '../types/execution';
import VersionHistoryPanel from '../components/versioning/VersionHistoryPanel';
import ToolMemoriesModal from '../components/tools/ToolMemoriesModal';
import BrandIcon from '../components/shared/BrandIcon';
import { getRuntimeConfig } from '../utils/runtimeConfig';
import type { ToolResponse, TestToolResponse, AuthMethod, PlaygroundResponse, NangoAuthStatusItem } from '../types/tool';
import { TOOL_CATEGORIES, ALL_CATEGORIZED_TOOLS, NANGO_SOURCE_TOOLS } from '../types/tool';

type TestStatus = 'idle' | 'testing' | 'success' | 'error';

function isNangoSource(tool: ToolResponse | null): boolean {
  return !!tool && tool.source_tool in NANGO_SOURCE_TOOLS;
}

function isLibraryTool(tool: ToolResponse | null): boolean {
  return !!tool && tool.tool_type === 'library';
}

function isMyDataSource(tool: ToolResponse | null): boolean {
  return !!tool && tool.source_tool === 'mydata_toolkit';
}

const DISPLAY_NAME_OVERRIDES: Record<string, string> = {
  nango_google_drive_toolkit: 'Google Drive',
  nango_google_sheets_toolkit: 'Google Sheets',
  nango_google_docs_toolkit: 'Google Docs',
  nango_google_slides_toolkit: 'Google Slides',
  google_search: 'Google Search',
  google_maps: 'Google Maps',
  nango_slack_toolkit: 'Slack',
  nango_telegram_toolkit: 'Telegram',
  url_context: 'URL Context',
  code_execution: 'Code Execution',
  draw_io: 'Draw.io',
  canva_toolkit: 'Canva',
  slidespeak_toolkit: 'SlideSpeak',
  alai_toolkit: 'Alai Presentations',
  nango_facebook_toolkit: 'Meta Ads',
  playwright_toolkit: 'Playwright',
  mydata_toolkit: 'myDATA Gov',
  mermaid_chart_toolkit: 'Mermaid Chart',
  excel_toolkit: 'Excel',
  word_toolkit: 'Word',
  powerpoint_toolkit: 'PowerPoint',
  markitdown_toolkit: 'MarkItDown',
  pdf_toolkit: 'PDF Converter',
  nango_google_calendar_toolkit: 'Google Calendar',
  nango_gmail_toolkit: 'Gmail',
  nango_github_toolkit: 'GitHub',
  nango_outlook_toolkit: 'Outlook',
  nango_linkedin_toolkit: 'LinkedIn',
  nango_linkedin_org_toolkit: 'LinkedIn Org',
  nango_asana_toolkit: 'Asana',
  nango_instagram_toolkit: 'Instagram',
  nango_zendesk_toolkit: 'Zendesk',
  nango_notion_toolkit: 'Notion',
  nango_confluence_toolkit: 'Confluence',
  nango_twitter_toolkit: 'Twitter / X',
  nango_gitlab_toolkit: 'GitLab',
  nango_onedrive_toolkit: 'OneDrive',
  nango_personio_recruiting_toolkit: 'Personio Recruiting',
  nango_sap_s4hana_toolkit: 'SAP S/4HANA Cloud',
  nango_mailchimp_toolkit: 'Mailchimp',
  nango_salesforce_toolkit: 'Salesforce CRM',
};

function formatToolName(name: string): string {
  const key = name.toLowerCase();
  if (DISPLAY_NAME_OVERRIDES[key]) return DISPLAY_NAME_OVERRIDES[key];
  return name
    .replace(/_/g, ' ')
    .replace(/\b\w/g, (c) => c.toUpperCase());
}

function toolTypeBadge(tool: ToolResponse) {
  if (tool.is_builtin) {
    return { label: 'Built-in', classes: 'bg-spotify-green/15 text-spotify-green border border-spotify-green/30' };
  }
  return { label: 'External', classes: 'bg-purple-500/15 text-purple-400 border border-purple-500/30' };
}

export default function ToolsPage() {
  const navigate = useNavigate();
  const tools = useToolStore((s) => s.tools);
  const loading = useToolStore((s) => s.loading);
  const fetchTools = useToolStore((s) => s.fetchTools);
  const createTool = useToolStore((s) => s.createTool);
  const updateTool = useToolStore((s) => s.updateTool);
  const deleteTool = useToolStore((s) => s.deleteTool);
  const addToast = useUIStore((s) => s.addToast);
  const { isToolAuthorized, refreshStatuses: loadNangoStatuses } = useToolAuthStatus();

  const [search, setSearch] = useState('');
  const [modalOpen, setModalOpen] = useState(false);
  const [editing, setEditing] = useState<ToolResponse | null>(null);
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [instructions, setInstructions] = useState('');
  const [url, setUrl] = useState('');
  const [authMethod, setAuthMethod] = useState<AuthMethod>('bearer');
  const [apiKey, setApiKey] = useState('');
  const [mydataUserId, setMydataUserId] = useState('');
  const [mydataSubKey, setMydataSubKey] = useState('');
  const [saving, setSaving] = useState(false);
  const [testModalTool, setTestModalTool] = useState<ToolResponse | null>(null);
  const [playgroundTool, setPlaygroundTool] = useState<ToolResponse | null>(null);
  const [historyTool, setHistoryTool] = useState<ToolResponse | null>(null);
  const [memoryTool, setMemoryTool] = useState<ToolResponse | null>(null);
  const [changeSummary, setChangeSummary] = useState('');
  const [selectedCategory, setSelectedCategory] = useState('email');

  const filteredTools = useMemo(() => {
    const q = search.toLowerCase().trim();
    if (!q) return tools;
    return tools.filter((t) =>
      t.name.toLowerCase().includes(q) ||
      (t.description ?? '').toLowerCase().includes(q) ||
      (t.source_tool ?? '').toLowerCase().includes(q)
    );
  }, [tools, search]);

  const groupedTools = useMemo(() => {
    const bySource = new Map<string, ToolResponse[]>();
    for (const t of filteredTools) {
      const key = t.source_tool?.toLowerCase() ?? '';
      if (!bySource.has(key)) bySource.set(key, []);
      bySource.get(key)!.push(t);
    }

    const sections: { key: string; label: string; tools: ToolResponse[] }[] = [];
    for (const cat of TOOL_CATEGORIES) {
      const catTools = cat.tools.flatMap((st) => bySource.get(st) ?? []);
      if (catTools.length > 0) sections.push({ key: cat.key, label: cat.label, tools: catTools });
    }

    const customTools = filteredTools.filter((t) => !ALL_CATEGORIZED_TOOLS.has(t.source_tool?.toLowerCase() ?? ''));
    if (customTools.length > 0) sections.push({ key: 'custom', label: 'Custom', tools: customTools });

    return sections;
  }, [filteredTools]);

  const isSearching = search.trim().length > 0;

  const displayedTools = useMemo(() => {
    if (isSearching) return filteredTools;
    const section = groupedTools.find((s) => s.key === selectedCategory);
    return section?.tools ?? [];
  }, [isSearching, filteredTools, groupedTools, selectedCategory]);

  const selectedLabel = useMemo(() => {
    if (isSearching) return 'Search Results';
    const section = groupedTools.find((s) => s.key === selectedCategory);
    if (section) return section.label;
    const cat = TOOL_CATEGORIES.find((c) => c.key === selectedCategory);
    return cat?.label ?? selectedCategory;
  }, [isSearching, groupedTools, selectedCategory]);

  const isBuiltin = editing?.is_builtin ?? false;
  const isNango = isNangoSource(editing);
  const isLibrary = isLibraryTool(editing);
  const isMyData = isMyDataSource(editing);

  useEffect(() => {
    fetchTools();
    handleOAuthReturn();
  }, [fetchTools]);

  function handleOAuthReturn() {
    const params = new URLSearchParams(window.location.search);

    const gmailAuth = params.get('gmail_auth');
    if (gmailAuth) {
      window.history.replaceState({}, '', window.location.pathname);
      if (gmailAuth === 'success') {
        addToast('Gmail authorized successfully', 'success');
        fetchTools();
      } else {
        addToast('Gmail authorization failed', 'error');
      }
      return;
    }

    const gcalAuth = params.get('gcal_auth');
    if (gcalAuth) {
      window.history.replaceState({}, '', window.location.pathname);
      if (gcalAuth === 'success') {
        addToast('Google Calendar authorized successfully', 'success');
        fetchTools();
      } else {
        addToast('Google Calendar authorization failed', 'error');
      }
      return;
    }

  }

  const openCreate = () => {
    setEditing(null);
    setName(''); setDescription(''); setInstructions('');
    setUrl(''); setAuthMethod('bearer'); setApiKey('');
    setMydataUserId(''); setMydataSubKey(''); setChangeSummary('');
    setModalOpen(true);
  };

  const openEdit = (t: ToolResponse) => {
    setEditing(t);
    setName(t.name); setDescription(t.description);
    setInstructions(t.instructions); setUrl(t.url);
    setAuthMethod(t.auth_method ?? 'api_key_query'); setApiKey('');
    setMydataUserId(''); setMydataSubKey(''); setChangeSummary('');
    setModalOpen(true);
  };

  const handleSave = async () => {
    if (!name.trim()) return;
    setSaving(true);
    try {
      let effectiveApiKey = apiKey;
      if (isMyData && (mydataUserId || mydataSubKey)) {
        effectiveApiKey = JSON.stringify({
          user_id: mydataUserId,
          subscription_key: mydataSubKey,
        });
      }

      if (editing) {
        const summaryField = changeSummary ? { change_summary: changeSummary } : {};
        const payload = isBuiltin
          ? {
              description,
              instructions,
              ...(effectiveApiKey ? { api_key: effectiveApiKey } : {}),
              ...summaryField,
            }
          : {
              name, description, instructions, url,
              auth_method: authMethod,
              ...(effectiveApiKey ? { api_key: effectiveApiKey } : {}),
              ...summaryField,
            };
        await updateTool(editing.id, payload);
        addToast('Tool updated', 'success');
      } else {
        await createTool({
          name, description, instructions, url,
          auth_method: authMethod,
          ...(effectiveApiKey ? { api_key: effectiveApiKey } : {}),
        });
        addToast('Tool created', 'success');
      }
      setModalOpen(false);
    } catch (err) {
      addToast((err as Error).message, 'error');
    } finally {
      setSaving(false);
    }
  };

  const handleDelete = async (id: string) => {
    if (!confirm('Delete this tool?')) return;
    try {
      await deleteTool(id);
      addToast('Tool deleted', 'success');
    } catch (err) {
      addToast((err as Error).message, 'error');
    }
  };

  return (
    <>
      <TopBar title="Tools">
        <Button onClick={openCreate}><Plus size={16} /> New Tool</Button>
      </TopBar>

      <div className="flex-1 flex overflow-hidden">
        {/* Category sidebar */}
        <aside className="w-56 shrink-0 bg-spotify-darkgray border-r border-spotify-gray flex flex-col">
          <div className="p-3">
            <SearchInput value={search} onChange={setSearch} placeholder="Search tools..." />
          </div>
          <nav className="flex-1 overflow-y-auto py-1" data-testid="category-sidebar">
            {groupedTools.map((section) => {
              const sectionActive = section.tools.filter((t) => isToolAuthorized(t)).length;
              return (
                <button
                  key={section.key}
                  type="button"
                  onClick={() => { setSelectedCategory(section.key); setSearch(''); }}
                  data-testid={`category-${section.key}`}
                  className={`w-full flex items-center justify-between px-4 py-2.5 text-sm font-medium transition-colors ${
                    !isSearching && selectedCategory === section.key
                      ? 'bg-spotify-gray text-spotify-white'
                      : 'text-spotify-silver hover:text-spotify-white hover:bg-spotify-gray/50'
                  }`}
                >
                  <span>{section.label}</span>
                  <span className="flex items-center gap-1.5">
                    <span className={`text-xs font-semibold ${
                      sectionActive > 0 ? 'text-purple-400' : 'text-spotify-lightgray'
                    }`}>
                      {sectionActive}/{section.tools.length}
                    </span>
                    <span className={`text-xs px-1.5 py-0.5 rounded-full ${
                      !isSearching && selectedCategory === section.key
                        ? 'bg-spotify-green/15 text-spotify-green'
                        : 'bg-spotify-gray text-spotify-lightgray'
                    }`}>
                      {section.tools.length}
                    </span>
                  </span>
                </button>
              );
            })}
          </nav>
        </aside>

        {/* Main content */}
        <div className="flex-1 overflow-y-auto p-6">
          {loading && tools.length === 0 ? (
            <div className="flex items-center justify-center h-64">
              <Loader2 className="animate-spin text-spotify-green" size={32} />
            </div>
          ) : !loading && tools.length === 0 ? (
            <div className="flex flex-col items-center justify-center h-64">
              <p className="text-spotify-silver mb-4">No tools registered yet.</p>
              <Button onClick={openCreate}><Plus size={16} /> Create Tool</Button>
            </div>
          ) : (
            <>
              <div className="flex items-center gap-3 mb-4">
                <h2 className="text-lg font-semibold text-spotify-white">{selectedLabel}</h2>
                <span className="text-xs text-spotify-lightgray">
                  {displayedTools.length} {displayedTools.length === 1 ? 'tool' : 'tools'}
                </span>
              </div>

              <div className="overflow-x-auto">
                <table className="w-full text-sm text-left">
                  <thead>
                    <tr className="border-b border-spotify-gray text-spotify-lightgray text-xs uppercase tracking-wider">
                      <th className="py-3 px-4">Name</th>
                      <th className="py-3 px-4">Type</th>
                      <th className="py-3 px-4">Description</th>
                      <th className="py-3 px-4">Auth</th>
                      <th className="py-3 px-4">Credentials</th>
                      <th className="py-3 px-4">Actions</th>
                    </tr>
                  </thead>
                  <tbody>
                    {displayedTools.map((t) => (
                      <tr key={t.id} className="border-b border-spotify-gray/50 hover:bg-spotify-gray/30 transition-colors">
                        <td className="py-3 px-4 text-spotify-white font-medium">
                          <span className="flex items-center gap-2">
                            <BrandIcon name={t.source_tool || t.name} size={16} className="shrink-0 opacity-80" />
                            {formatToolName(t.name)}
                          </span>
                        </td>
                        <td className="py-3 px-4">
                          {(() => { const b = toolTypeBadge(t); return (
                            <span className={`px-2 py-0.5 rounded-full text-xs ${b.classes}`}>{b.label}</span>
                          ); })()}
                        </td>
                        <td className="py-3 px-4 text-spotify-silver max-w-[200px] truncate">{t.description}</td>
                        <td className="py-3 px-4">
                          <span className="px-2 py-0.5 rounded-full text-xs bg-spotify-gray text-spotify-silver">
                            {isNangoSource(t) ? 'OAuth'
                              : t.auth_method === 'bearer' ? 'Bearer'
                              : t.auth_method === 'api_key_query' ? 'API Key'
                              : 'No Auth'}
                          </span>
                        </td>
                        <td className="py-3 px-4">
                          <span className={`text-xs ${
                            isToolAuthorized(t) ? 'text-spotify-green' : 'text-spotify-lightgray'
                          }`}>
                            {isToolAuthorized(t) ? 'Authorized' : 'Not Authorized'}
                          </span>
                        </td>
                        <td className="py-3 px-4">
                          <div className="flex gap-2">
                            {!isLibraryTool(t) && (
                              <Button size="sm" variant="ghost" onClick={() => setTestModalTool(t)}>
                                <Zap size={12} /> Test Connection
                              </Button>
                            )}
                            {!isLibraryTool(t) && (
                              <Button size="sm" variant="ghost" onClick={() => navigate(`/tools/${t.id}/instructions`)} title="Instructions Creator">
                                <BookOpen size={12} />
                              </Button>
                            )}
                            <Button size="sm" variant="ghost" onClick={() => setPlaygroundTool(t)} title="Playground">
                              <FlaskConical size={12} />
                            </Button>
                            <Button size="sm" variant="ghost" onClick={() => setHistoryTool(t)} title="Version history"><History size={12} /></Button>
                            <Button size="sm" variant="ghost" onClick={() => setMemoryTool(t)} title="Tool memories"><Brain size={12} /></Button>
                            <Button size="sm" variant="ghost" onClick={() => openEdit(t)}><Edit2 size={12} /></Button>
                            {!t.is_builtin && (
                              <Button size="sm" variant="ghost" onClick={() => handleDelete(t.id)}><Trash2 size={12} /></Button>
                            )}
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              {displayedTools.length === 0 && (
                <div className="flex items-center justify-center h-40 text-spotify-silver text-sm">
                  {isSearching ? 'No tools match your search.' : 'No tools in this category.'}
                </div>
              )}
            </>
          )}
        </div>
      </div>

      <Modal open={modalOpen} onClose={() => setModalOpen(false)} title={editing ? 'Edit Tool' : 'Create Tool'} size="large">
        <div className="flex flex-col flex-1 min-h-0 gap-4">
          {isBuiltin && (
            <div className={`flex items-center gap-2 p-3 rounded-lg shrink-0 ${
              isLibrary
                ? 'bg-blue-500/10 border border-blue-500/20'
                : 'bg-spotify-green/10 border border-spotify-green/20'
            }`}>
              <Shield size={14} className={isLibrary ? 'text-blue-400 shrink-0' : 'text-spotify-green shrink-0'} />
              <p className={`text-xs ${isLibrary ? 'text-blue-400' : 'text-spotify-green'}`}>
                {isLibrary
                  ? 'Gemini-native tool. No additional credentials required — uses your configured Gemini API key. Only works with Gemini models.'
                  : isNango
                    ? 'This is a built-in tool. Authorize via OAuth below to connect.'
                    : 'This is a built-in tool. You can edit the description, instructions, and API key.'}
              </p>
            </div>
          )}

          <div className="shrink-0 space-y-4">
            <Input
              label="Name"
              placeholder="Tool name"
              value={name}
              onChange={(e) => setName(e.target.value)}
              disabled={isBuiltin}
            />

            <TextArea
              label="Description"
              placeholder="What does this tool do?"
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              rows={4}
            />
          </div>

          <div className="flex flex-col flex-1 min-h-0">
            <TextArea
              label="Instructions"
              placeholder="Usage instructions for the LLM agent"
              value={instructions}
              onChange={(e) => setInstructions(e.target.value)}
              fill
            />
          </div>

          {!isBuiltin && (
            <div className="shrink-0 space-y-4">
              <Input label="MCP Server URL" placeholder="https://mcp-server.example.com/mcp" value={url} onChange={(e) => setUrl(e.target.value)} />
              <Select label="Auth Method" value={authMethod} onChange={(e) => setAuthMethod(e.target.value as AuthMethod)}
                options={[
                  { value: 'none', label: 'None' },
                  { value: 'bearer', label: 'Bearer Token' },
                  { value: 'api_key_query', label: 'API Key (query param)' },
                ]} />
            </div>
          )}

          <div className="shrink-0">
            {isLibrary ? null
              : isNango && editing ? (
                <NangoOAuthSection
                  sourceTool={editing.source_tool}
                  onAuthComplete={() => { fetchTools(); loadNangoStatuses(); }}
                />
              ) : isMyData ? (
                <div className="space-y-3">
                  <label className="text-sm text-spotify-silver font-medium">AADE myDATA Credentials</label>
                  <Input
                    label="User ID (aade-user-id)"
                    placeholder={editing?.has_api_key ? '********' : 'Enter your AADE User ID'}
                    value={mydataUserId}
                    onChange={(e) => setMydataUserId(e.target.value)}
                  />
                  <Input
                    label="Subscription Key (API Key)"
                    type="password"
                    placeholder={editing?.has_api_key ? '********' : 'Enter your AADE subscription key'}
                    value={mydataSubKey}
                    onChange={(e) => setMydataSubKey(e.target.value)}
                  />
                </div>
              ) : isBuiltin ? (
                <Input
                  label="API Key"
                  type="password"
                  placeholder={editing?.has_api_key ? '********' : 'Enter API key'}
                  value={apiKey}
                  onChange={(e) => setApiKey(e.target.value)}
                />
              ) : authMethod !== 'none' ? (
                <Input
                  label={authMethod === 'bearer' ? 'Bearer Token' : 'API Key'}
                  type="password"
                  placeholder={editing?.has_api_key ? '********' : authMethod === 'bearer' ? 'Enter bearer token' : 'Enter API key'}
                  value={apiKey}
                  onChange={(e) => setApiKey(e.target.value)}
                />
              ) : null}
          </div>

          {editing && (
            <div className="shrink-0">
              <Input
                label="Change Summary (optional)"
                placeholder="Briefly describe what changed..."
                value={changeSummary}
                onChange={(e) => setChangeSummary(e.target.value)}
              />
            </div>
          )}

          <div className="flex justify-end gap-3 pt-2 shrink-0">
            <Button variant="secondary" onClick={() => setModalOpen(false)}>Cancel</Button>
            <Button onClick={handleSave} disabled={(!isBuiltin && !name.trim()) || saving}>
              {saving ? 'Saving...' : editing ? 'Update' : 'Create'}
            </Button>
          </div>
        </div>
      </Modal>

      <TestConnectionModal
        tool={testModalTool}
        open={!!testModalTool}
        onClose={() => setTestModalTool(null)}
      />

      <ToolPlaygroundModal
        tool={playgroundTool}
        open={!!playgroundTool}
        onClose={() => setPlaygroundTool(null)}
      />

      <VersionHistoryPanel
        open={!!historyTool}
        onClose={() => setHistoryTool(null)}
        entityType="tool"
        entityId={historyTool?.id ?? ''}
        entityName={historyTool?.name ?? ''}
        onReverted={fetchTools}
      />

      <ToolMemoriesModal
        open={!!memoryTool}
        onClose={() => setMemoryTool(null)}
        toolId={memoryTool?.id ?? ''}
        toolName={memoryTool ? formatToolName(memoryTool.name) : ''}
      />
    </>
  );
}

function NangoOAuthSection({
  sourceTool,
  onAuthComplete,
}: {
  sourceTool: string;
  onAuthComplete: () => void;
}) {
  const addToast = useUIStore((s) => s.addToast);
  const [busy, setBusy] = useState(false);
  const [connected, setConnected] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    nangoAuthStatus()
      .then((items: NangoAuthStatusItem[]) => {
        const match = items.find((i) => i.source_tool === sourceTool);
        setConnected(match?.connected ?? false);
      })
      .catch(() => setConnected(false));
  }, [sourceTool]);

  const displayName = DISPLAY_NAME_OVERRIDES[sourceTool] ?? formatToolName(sourceTool);

  const handleAuthorize = async () => {
    setBusy(true);
    setError('');
    try {
      const { session_token } = await nangoAuthStart(sourceTool);
      const nangoModule = await import('@nangohq/frontend');
      const Nango = nangoModule.default;
      const nangoApiUrl = getRuntimeConfig('VITE_NANGO_PUBLIC_URL') || 'http://localhost:3003';
      const nangoConnectUrl = getRuntimeConfig('VITE_NANGO_CONNECT_URL') || 'http://localhost:3009';
      const nango = new Nango({ host: nangoApiUrl });
      const connectUI = nango.openConnectUI({
        baseURL: nangoConnectUrl,
        apiURL: nangoApiUrl,
        onEvent: async (event: import('@nangohq/frontend').ConnectUIEvent) => {
          if (event.type === 'connect') {
            try {
              await nangoSaveConnection(sourceTool, event.payload.connectionId);
              setConnected(true);
              onAuthComplete();
              addToast(`${displayName} connected`, 'success');
            } catch (err) {
              setError((err as Error).message);
            }
          }
          if (event.type === 'close') {
            setBusy(false);
          }
        },
      });
      connectUI.setSessionToken(session_token);
    } catch (err) {
      setError((err as Error).message);
      setBusy(false);
    }
  };

  const handleDisconnect = async () => {
    setBusy(true);
    setError('');
    try {
      await nangoAuthDisconnect(sourceTool);
      setConnected(false);
      onAuthComplete();
      addToast(`${displayName} disconnected`, 'success');
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  if (connected) {
    return (
      <div className="space-y-2">
        <label className="flex items-center gap-2 text-sm text-spotify-silver font-medium">
          <BrandIcon name={sourceTool} size={16} className="opacity-80" />
          {displayName} Authorization
        </label>
        <div className="flex items-center gap-3">
          <span className="flex items-center gap-1.5 text-xs text-spotify-green">
            <CheckCircle2 size={14} /> Connected
          </span>
          <Button size="sm" variant="secondary" onClick={handleDisconnect} disabled={busy}>
            Disconnect
          </Button>
          <Button size="sm" variant="secondary" onClick={handleAuthorize} disabled={busy}>
            <ExternalLink size={12} /> Re-authorize
          </Button>
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-3">
      <label className="flex items-center gap-2 text-sm text-spotify-silver font-medium">
        <BrandIcon name={sourceTool} size={16} className="opacity-80" />
        {displayName} Authorization
      </label>
      <p className="text-xs text-spotify-lightgray">
        Connect your {displayName} account via OAuth. A modal will open to complete authorization.
      </p>
      {error && <p className="text-xs text-red-400">{error}</p>}
      <Button onClick={handleAuthorize} disabled={busy}>
        {busy
          ? <><Loader2 size={14} className="animate-spin" /> Connecting...</>
          : <><ExternalLink size={14} /> Authorize {displayName}</>
        }
      </Button>
    </div>
  );
}

const DESC_TRUNCATE_LENGTH = 80;

function generateInstructions(tools: Array<{ name: string; description: string }>): string {
  const lines = tools.map((t) => `- ${t.name}: ${t.description}`);
  return `Available tools:\n${lines.join('\n')}`;
}

function TestConnectionModal({
  tool, open, onClose,
}: {
  tool: ToolResponse | null;
  open: boolean;
  onClose: () => void;
}) {
  const testConnection = useToolStore((s) => s.testConnection);
  const updateTool = useToolStore((s) => s.updateTool);
  const addToast = useUIStore((s) => s.addToast);
  const [status, setStatus] = useState<TestStatus>('idle');
  const [message, setMessage] = useState('');
  const [loadedTools, setLoadedTools] = useState<Array<{ name: string; description: string }>>([]);
  const [updating, setUpdating] = useState(false);

  const handleClose = () => {
    setStatus('idle');
    setMessage('');
    setLoadedTools([]);
    onClose();
  };

  const handleTest = async () => {
    if (!tool) return;
    setStatus('testing');
    setMessage('');
    setLoadedTools([]);
    try {
      const result: TestToolResponse = await testConnection(tool.id);
      setStatus(result.success ? 'success' : 'error');
      setMessage(result.message);
      if (result.success && result.details.tools) {
        setLoadedTools(result.details.tools);
      }
    } catch (err) {
      setStatus('error');
      setMessage((err as Error).message);
    }
  };

  const handleUpdateInstructions = async () => {
    if (!tool || loadedTools.length === 0) return;
    setUpdating(true);
    try {
      const instructions = generateInstructions(loadedTools);
      await updateTool(tool.id, {
        instructions,
        change_summary: 'Auto-updated from MCP connection test',
      });
      addToast('Instructions updated', 'success');
    } catch (err) {
      addToast((err as Error).message, 'error');
    } finally {
      setUpdating(false);
    }
  };

  return (
    <Modal open={open} onClose={handleClose} title={`Test Connection — ${tool ? formatToolName(tool.name) : ''}`} size="large">
      <div className="space-y-4">
        <div className="flex items-center gap-3">
          <Button
            variant="secondary"
            onClick={handleTest}
            disabled={status === 'testing'}
          >
            {status === 'testing' ? (
              <><Loader2 size={14} className="animate-spin" /> Testing...</>
            ) : (
              <><Zap size={14} /> Test Connection</>
            )}
          </Button>
          {status === 'success' && (
            <span className="flex items-center gap-1.5 text-xs text-spotify-green">
              <CheckCircle2 size={14} /> {message}
            </span>
          )}
          {status === 'error' && (
            <span className="flex items-center gap-1.5 text-xs text-red-400">
              <XCircle size={14} /> {message}
            </span>
          )}
          {status === 'success' && loadedTools.length > 0 && (
            <Button
              variant="secondary"
              onClick={handleUpdateInstructions}
              disabled={updating}
              className="ml-auto"
            >
              {updating ? (
                <><Loader2 size={14} className="animate-spin" /> Updating...</>
              ) : (
                <><RefreshCw size={14} /> Update Instructions</>
              )}
            </Button>
          )}
        </div>

        {status === 'success' && loadedTools.length > 0 && (
          <div className="border border-spotify-gray rounded-lg overflow-hidden">
            <table className="w-full text-sm text-left">
              <thead>
                <tr className="border-b border-spotify-gray bg-spotify-gray/40 text-spotify-lightgray text-xs uppercase tracking-wider">
                  <th className="py-2 px-4">Name</th>
                  <th className="py-2 px-4">Description</th>
                </tr>
              </thead>
              <tbody>
                {loadedTools.map((lt) => (
                  <tr key={lt.name} className="border-b border-spotify-gray/50 last:border-b-0">
                    <td className="py-2 px-4 text-spotify-white font-medium whitespace-nowrap">
                      {lt.name}
                    </td>
                    <td className="py-2 px-4 text-spotify-silver" title={lt.description}>
                      {lt.description.length > DESC_TRUNCATE_LENGTH
                        ? `${lt.description.slice(0, DESC_TRUNCATE_LENGTH)}...`
                        : lt.description}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        <div className="flex justify-end pt-2">
          <Button variant="secondary" onClick={handleClose}>Close</Button>
        </div>
      </div>
    </Modal>
  );
}

const PLAYGROUND_ACCEPTED_TYPES = [
  'image/jpeg', 'image/png', 'image/gif', 'image/webp',
  'application/pdf',
  'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
  'application/vnd.ms-excel',
  'application/vnd.openxmlformats-officedocument.presentationml.presentation',
  'application/vnd.ms-powerpoint',
  'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
  'application/msword',
];
const PLAYGROUND_ACCEPT_STRING = PLAYGROUND_ACCEPTED_TYPES.join(',');

function fileTypeLabel(mime: string): string {
  if (mime.startsWith('image/')) return 'Image';
  if (mime.includes('pdf')) return 'PDF';
  if (mime.includes('spreadsheet') || mime.includes('excel')) return 'Excel';
  if (mime.includes('presentation') || mime.includes('powerpoint')) return 'PowerPoint';
  if (mime.includes('wordprocessingml') || mime === 'application/msword') return 'Word';
  return 'File';
}

type PlaygroundStatus = 'idle' | 'running' | 'done' | 'error';

function ToolPlaygroundModal({
  tool, open, onClose,
}: {
  tool: ToolResponse | null;
  open: boolean;
  onClose: () => void;
}) {
  const [prompt, setPrompt] = useState('');
  const [status, setStatus] = useState<PlaygroundStatus>('idle');
  const [result, setResult] = useState<PlaygroundResponse | null>(null);
  const [requestError, setRequestError] = useState('');
  const [planOpen, setPlanOpen] = useState(false);
  const [thinkingOpen, setThinkingOpen] = useState(false);
  const [attachments, setAttachments] = useState<Attachment[]>([]);
  const [uploading, setUploading] = useState(false);
  const fileInputRef = useRef<HTMLInputElement>(null);

  const handleClose = () => {
    setPrompt('');
    setStatus('idle');
    setResult(null);
    setRequestError('');
    setPlanOpen(false);
    setThinkingOpen(false);
    setAttachments([]);
    setUploading(false);
    onClose();
  };

  const handleUpload = useCallback(async (files: FileList | null) => {
    if (!files || files.length === 0) return;
    setUploading(true);
    setRequestError('');
    try {
      for (const file of Array.from(files)) {
        const res = await uploadAttachment(file, { pdfOcrMode: 'markitdown' });
        setAttachments((prev) => [...prev, res.attachment]);
      }
    } catch (err) {
      setRequestError(err instanceof Error ? err.message : 'Upload failed');
    } finally {
      setUploading(false);
      if (fileInputRef.current) fileInputRef.current.value = '';
    }
  }, []);

  const removeAttachment = useCallback((idx: number) => {
    setAttachments((prev) => prev.filter((_, i) => i !== idx));
  }, []);

  const handleRun = async () => {
    if (!tool || (!prompt.trim() && attachments.length === 0)) return;
    setStatus('running');
    setResult(null);
    setRequestError('');
    try {
      const sentAttachments = attachments.length > 0 ? [...attachments] : undefined;
      const res = await runToolPlayground(tool.id, prompt.trim(), sentAttachments);
      setResult(res);
      setStatus(res.success ? 'done' : 'error');
    } catch (err) {
      setRequestError((err as Error).message);
      setStatus('error');
    }
  };

  const handleKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === 'Enter' && (e.ctrlKey || e.metaKey) && status !== 'running') {
      handleRun();
    }
  };

  return (
    <Modal open={open} onClose={handleClose} title={`Playground — ${tool ? formatToolName(tool.name) : ''}`} size="large">
      <div className="flex flex-col gap-4 max-h-[70vh]">
        <div className="shrink-0">
          <TextArea
            label="Prompt"
            placeholder="Describe what you want to test (e.g. 'Search for recent news about AI')"
            value={prompt}
            onChange={(e) => setPrompt(e.target.value)}
            onKeyDown={handleKeyDown}
            rows={3}
          />
          <div className="flex items-center justify-between mt-1">
            <p className="text-[11px] text-spotify-lightgray">Ctrl+Enter to run</p>
            <input
              ref={fileInputRef}
              type="file"
              accept={PLAYGROUND_ACCEPT_STRING}
              multiple
              className="hidden"
              onChange={(e) => handleUpload(e.target.files)}
            />
            <button
              type="button"
              onClick={() => fileInputRef.current?.click()}
              disabled={status === 'running' || uploading}
              className="flex items-center gap-1 text-[11px] text-spotify-lightgray hover:text-spotify-white disabled:opacity-40 transition-colors"
              title="Attach files (PDF, images, Excel, Word, PowerPoint)"
            >
              {uploading ? <Loader2 size={12} className="animate-spin" /> : <Paperclip size={12} />}
              Attach
            </button>
          </div>
        </div>

        {attachments.length > 0 && (
          <div className="flex flex-wrap gap-1.5 shrink-0">
            {attachments.map((att, idx) => (
              <span
                key={att.file_url}
                className="inline-flex items-center gap-1.5 px-2 py-1 rounded-full text-[11px] bg-spotify-gray text-spotify-silver border border-spotify-gray"
              >
                {fileTypeLabel(att.mime_type)}: {att.original_name}
                <button type="button" onClick={() => removeAttachment(idx)} className="hover:text-spotify-white">
                  <X size={10} />
                </button>
              </span>
            ))}
          </div>
        )}

        <div className="flex items-center gap-3 shrink-0">
          <Button onClick={handleRun} disabled={status === 'running' || (!prompt.trim() && attachments.length === 0)}>
            {status === 'running' ? (
              <><Loader2 size={14} className="animate-spin" /> Running...</>
            ) : (
              <><FlaskConical size={14} /> Run</>
            )}
          </Button>
          {status === 'done' && result?.success && (
            <span className="flex items-center gap-1.5 text-xs text-spotify-green">
              <CheckCircle2 size={14} /> Completed successfully
            </span>
          )}
          {status === 'error' && !requestError && result && (
            <span className="flex items-center gap-1.5 text-xs text-amber-400">
              <XCircle size={14} /> Completed with errors
            </span>
          )}
          {requestError && (
            <span className="flex items-center gap-1.5 text-xs text-red-400">
              <XCircle size={14} /> {requestError}
            </span>
          )}
        </div>

        {result && (
          <div className="flex-1 overflow-y-auto space-y-4 min-h-0">
            {result.plan && (
              <div className="border border-blue-500/30 rounded-lg overflow-hidden">
                <button
                  type="button"
                  className="w-full flex items-center gap-2 px-4 py-2.5 bg-blue-500/10 text-left hover:bg-blue-500/15 transition-colors"
                  onClick={() => setPlanOpen(!planOpen)}
                >
                  <span className="transition-transform duration-200" style={{ display: 'inline-flex', transform: planOpen ? 'rotate(0deg)' : 'rotate(-90deg)' }}>
                    <ChevronDown size={14} className="text-blue-400" />
                  </span>
                  <span className="text-xs font-semibold text-blue-400 uppercase tracking-wider">Execution Plan</span>
                </button>
                {planOpen && (
                  <div className="px-4 py-3 text-sm text-spotify-silver whitespace-pre-wrap bg-blue-500/5 max-h-60 overflow-y-auto">
                    {result.plan}
                  </div>
                )}
              </div>
            )}

            {result.thinking && (
              <div className="border border-spotify-gray rounded-lg overflow-hidden">
                <button
                  type="button"
                  className="w-full flex items-center gap-2 px-4 py-2.5 bg-spotify-gray/40 text-left hover:bg-spotify-gray/60 transition-colors"
                  onClick={() => setThinkingOpen(!thinkingOpen)}
                >
                  <span className="transition-transform duration-200" style={{ display: 'inline-flex', transform: thinkingOpen ? 'rotate(0deg)' : 'rotate(-90deg)' }}>
                    <ChevronDown size={14} className="text-spotify-silver" />
                  </span>
                  <span className="text-xs font-semibold text-spotify-silver uppercase tracking-wider">LLM Thinking</span>
                </button>
                {thinkingOpen && (
                  <div className="px-4 py-3 text-sm text-spotify-silver whitespace-pre-wrap bg-spotify-darkgray/50 max-h-60 overflow-y-auto">
                    {result.thinking}
                  </div>
                )}
              </div>
            )}

            {result.steps.length > 0 && (
              <div>
                <h4 className="text-xs font-semibold text-spotify-silver uppercase tracking-wider mb-2">
                  Execution Steps ({result.steps.length})
                </h4>
                <div className="space-y-2">
                  {result.steps.map((step, idx) => (
                    <div key={idx} className={`border rounded-lg p-3 ${
                      step.success
                        ? 'border-spotify-green/30 bg-spotify-green/5'
                        : 'border-red-500/30 bg-red-500/5'
                    }`}>
                      <div className="flex items-center gap-2 mb-2">
                        {step.success ? (
                          <CheckCircle2 size={14} className="text-spotify-green shrink-0" />
                        ) : (
                          <XCircle size={14} className="text-red-400 shrink-0" />
                        )}
                        <span className="text-sm font-medium text-spotify-white">
                          {step.tool_name}
                        </span>
                        <span className={`text-[10px] px-1.5 py-0.5 rounded-full ${
                          step.success
                            ? 'bg-spotify-green/15 text-spotify-green'
                            : 'bg-red-500/15 text-red-400'
                        }`}>
                          {step.success ? 'OK' : 'FAILED'}
                        </span>
                      </div>
                      <div className="ml-5 space-y-1.5">
                        <div>
                          <span className="text-[11px] text-spotify-lightgray uppercase">Arguments</span>
                          <pre className="text-xs text-spotify-silver bg-spotify-darkgray/60 rounded p-2 mt-0.5 overflow-x-auto max-h-32 overflow-y-auto">
                            {JSON.stringify(step.tool_args, null, 2)}
                          </pre>
                        </div>
                        {step.result != null && (
                          <div>
                            <span className="text-[11px] text-spotify-lightgray uppercase">Result</span>
                            <pre className="text-xs text-spotify-silver bg-spotify-darkgray/60 rounded p-2 mt-0.5 overflow-x-auto max-h-48 overflow-y-auto">
                              {typeof step.result === 'string' ? step.result : JSON.stringify(step.result, null, 2)}
                            </pre>
                          </div>
                        )}
                        {step.error && (
                          <div>
                            <span className="text-[11px] text-red-400 uppercase">Error</span>
                            <pre className="text-xs text-red-300 bg-red-500/10 rounded p-2 mt-0.5 overflow-x-auto">
                              {step.error}
                            </pre>
                          </div>
                        )}
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            )}

            {result.final_answer && (
              <div className="border border-spotify-gray rounded-lg p-4">
                <h4 className="text-xs font-semibold text-spotify-silver uppercase tracking-wider mb-2">
                  Final Answer
                </h4>
                <div className="text-sm text-spotify-white whitespace-pre-wrap">
                  {result.final_answer}
                </div>
              </div>
            )}

            {result.error && !result.steps.length && (
              <div className="border border-red-500/30 bg-red-500/5 rounded-lg p-4">
                <h4 className="text-xs font-semibold text-red-400 uppercase tracking-wider mb-2">Error</h4>
                <p className="text-sm text-red-300">{result.error}</p>
              </div>
            )}
          </div>
        )}

        <div className="flex justify-end pt-2 shrink-0">
          <Button variant="secondary" onClick={handleClose}>Close</Button>
        </div>
      </div>
    </Modal>
  );
}
