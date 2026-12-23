import { useEffect, useMemo, useState, useRef, useCallback } from 'react';
import { asAddress } from '../utils/savedKey';
import {
  apiKeyFields, connectionChanged, connectionFields, connectionProblem, connectionText, enterAgainReason, rowsOf, savedConnection,
} from '../utils/toolConnection';
import type { PastedServer } from '../utils/mcpConfig';
import { useCanBuild } from '../hooks/useRole';
import { useNavigate } from 'react-router-dom';
import { useToolStore } from '../stores/toolStore';
import { useUIStore } from '../stores/uiStore';
import { runToolPlayground } from '../api/tools';
import { uploadAttachment } from '../api/execution';
import { ACCEPTED_DOCUMENTS, fileTypeLabel } from '../utils/attachments';
import TopBar from '../components/layout/TopBar';
import Button from '../components/shared/Button';
import SaveError from '../components/shared/SaveError';
import SearchInput from '../components/shared/SearchInput';
import Modal from '../components/shared/Modal';
import Input from '../components/shared/Input';
import TextArea from '../components/shared/TextArea';
import Select from '../components/shared/Select';
import Toggle from '../components/shared/Toggle';
import {
  Plus, Edit2, Trash2, Loader2, Zap,
  CheckCircle2, XCircle, Shield,
  ChevronDown, RefreshCw, BookOpen, FlaskConical, History, Brain,
  Paperclip, X, KeyRound,
} from 'lucide-react';
import type { Attachment } from '../types/execution';
import VersionHistoryPanel from '../components/versioning/VersionHistoryPanel';
import ConnectionFields from '../components/tools/ConnectionFields';
import FirstStartNote from '../components/tools/FirstStartNote';
import NameValueRows from '../components/tools/NameValueRows';
import PasteConfig from '../components/tools/PasteConfig';
import ToolMemoriesModal from '../components/tools/ToolMemoriesModal';
import OAuthFields, { type OAuthValues } from '../components/tools/OAuthFields';
import OAuthConnection from '../components/tools/OAuthConnection';
import BrandIcon from '../components/shared/BrandIcon';
import type { ToolResponse, TestToolResponse, AuthMethod, PlaygroundResponse } from '../types/tool';
import { TOOL_CATEGORIES, ALL_CATEGORIZED_TOOLS, isGoogleMaps, isToolAuthorized } from '../types/tool';

type TestStatus = 'idle' | 'testing' | 'success' | 'error';

const DISPLAY_NAME_OVERRIDES: Record<string, string> = {
  draw_io: 'Draw.io',
  excel_toolkit: 'Excel',
  word_toolkit: 'Word',
  powerpoint_toolkit: 'PowerPoint',
  markitdown_toolkit: 'MarkItDown',
  pdf_toolkit: 'PDF Converter',
  yahoo_finance_toolkit: 'Yahoo Finance',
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

function authBadge(tool: ToolResponse) {
  const classes = 'bg-spotify-gray text-spotify-silver';
  if (isGoogleMaps(tool)) {
    return tool.has_api_key
      ? { label: 'Key set', classes }
      : { label: 'Needs a key', classes: 'bg-amber-500/15 text-amber-400 border border-amber-500/30' };
  }
  if (tool.is_builtin) return { label: 'No Auth', classes };
  // The server tells only builders what a tool runs, and whether it has variables.
  if (tool.transport === 'stdio' && !tool.command) return { label: 'Not shown', classes };
  if (tool.transport === 'stdio') return { label: tool.env_names?.length ? 'Environment' : 'No Auth', classes };
  if (tool.auth_method === 'bearer') return { label: 'Bearer', classes };
  if (tool.auth_method === 'api_key_query') return { label: 'API Key', classes };
  if (tool.auth_method === 'oauth') return { label: 'OAuth', classes };
  if (tool.header_names?.length) return { label: 'Headers', classes };
  return { label: 'No Auth', classes };
}

const savedOAuth = (t: ToolResponse | null): OAuthValues => ({
  clientId: t?.oauth_client_id ?? '', secret: '', scopes: t?.oauth_scopes ?? '',
});

/** Only what changed, since the server forgets every connection to the tool when its client changes. */
function oauthFields(o: OAuthValues, saved: OAuthValues) {
  return {
    ...(o.clientId.trim() !== saved.clientId ? { oauth_client_id: o.clientId.trim() } : {}),
    ...(o.secret ? { oauth_client_secret: o.secret } : {}),
    ...(o.scopes.trim() !== saved.scopes ? { oauth_scopes: o.scopes.trim() } : {}),
  };
}

const REMOVE_KEY = 'Remove the saved key? Agents cannot use Google Maps until a new key is saved. '
  + 'The key itself stays valid at Google until you revoke it there.';

export default function ToolsPage() {
  const navigate = useNavigate();
  const tools = useToolStore((s) => s.tools);
  const loading = useToolStore((s) => s.loading);
  const fetchTools = useToolStore((s) => s.fetchTools);
  const createTool = useToolStore((s) => s.createTool);
  const updateTool = useToolStore((s) => s.updateTool);
  const deleteTool = useToolStore((s) => s.deleteTool);
  const addToast = useUIStore((s) => s.addToast);

  const [search, setSearch] = useState('');
  const canBuild = useCanBuild();
  const [modalOpen, setModalOpen] = useState(false);
  const [editing, setEditing] = useState<ToolResponse | null>(null);
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [instructions, setInstructions] = useState('');
  const [connection, setConnection] = useState(() => savedConnection(null));
  /** From the first try to save on, the form says what is missing. */
  const [tried, setTried] = useState(false);
  const [authMethod, setAuthMethod] = useState<AuthMethod>('bearer');
  const [apiKey, setApiKey] = useState('');
  const [oauth, setOAuth] = useState(() => savedOAuth(null));
  const [deepAgents, setDeepAgents] = useState(false);
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState('');
  const keyFieldRef = useRef<HTMLDivElement>(null);
  const [testModalTool, setTestModalTool] = useState<ToolResponse | null>(null);
  const [playgroundTool, setPlaygroundTool] = useState<ToolResponse | null>(null);
  const [historyTool, setHistoryTool] = useState<ToolResponse | null>(null);
  const [memoryTool, setMemoryTool] = useState<ToolResponse | null>(null);
  const [changeSummary, setChangeSummary] = useState('');
  const [chosenCategory, setChosenCategory] = useState<string | null>(null);

  const filteredTools = useMemo(() => {
    const q = search.toLowerCase().trim();
    if (!q) return tools;
    return tools.filter((t) =>
      t.name.toLowerCase().includes(q) ||
      (t.description ?? '').toLowerCase().includes(q) ||
      (t.source_tool ?? '').toLowerCase().includes(q) ||
      (canBuild && connectionText(t).toLowerCase().includes(q))
    );
  }, [tools, search, canBuild]);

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
  const selectedCategory = chosenCategory ?? groupedTools[0]?.key ?? '';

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
  const savedDeepAgents = editing?.deep_agents ?? false;
  const googleMaps = !!editing && isGoogleMaps(editing);
  const isStdio = !isBuiltin && connection.transport === 'stdio';
  const hasAuthMethod = !isBuiltin && !isStdio;
  const isBearer = !isBuiltin && authMethod === 'bearer';
  const isOAuth = hasAuthMethod && authMethod === 'oauth';
  const usesKey = hasAuthMethod && authMethod !== 'none' && !isOAuth;
  /** A saved key is for the address that it was typed for. */
  const keyStaysBehind = hasAuthMethod && !!editing?.has_api_key && asAddress(connection.url) !== asAddress(editing.url);
  const needsKey = keyStaysBehind && usesKey && !apiKey.trim();
  const enterAgain = !isBuiltin && editing ? enterAgainReason(connection, editing) : '';
  const problem = !isBuiltin && tried ? connectionProblem(connection, authMethod) : null;

  useEffect(() => {
    fetchTools();
  }, [fetchTools]);

  const openCreate = () => {
    setEditing(null);
    setName(''); setDescription(''); setInstructions('');
    setConnection(savedConnection(null)); setTried(false); setAuthMethod('bearer'); setApiKey('');
    setOAuth(savedOAuth(null));
    setDeepAgents(false);
    setChangeSummary('');
    setSaveError('');
    setModalOpen(true);
  };

  const openEdit = (t: ToolResponse) => {
    setEditing(t);
    setName(t.name); setDescription(t.description);
    setInstructions(t.instructions); setConnection(savedConnection(t)); setTried(false);
    setAuthMethod(t.auth_method ?? 'api_key_query'); setApiKey('');
    setOAuth(savedOAuth(t));
    setDeepAgents(t.deep_agents ?? false);
    setChangeSummary('');
    setSaveError('');
    setModalOpen(true);
  };

  const handlePaste = (pastedName: string, server: PastedServer) => {
    if (!name.trim()) setName(pastedName);
    setConnection((c) => (server.transport === 'stdio'
      ? { ...c, transport: 'stdio', command: server.command, args: server.args.join('\n'), env: rowsOf(server.env) }
      : { ...c, transport: server.transport, url: server.url, headers: rowsOf(server.headers) }));
    // A config has no key apart from its headers.
    if (server.transport !== 'stdio') { setAuthMethod('none'); setApiKey(''); }
    setTried(false);
  };

  const handleSave = async () => {
    if (!name.trim()) return;
    setTried(true);
    if (!isBuiltin && connectionProblem(connection, authMethod)) return;
    setSaving(true);
    setSaveError('');
    try {
      if (editing) {
        const optionalFields = {
          ...(deepAgents !== savedDeepAgents ? { deep_agents: deepAgents } : {}),
          ...(changeSummary ? { change_summary: changeSummary } : {}),
        };
        // The server refuses a change of the address, source or auth method of a built-in tool.
        const payload = isBuiltin
          ? {
              description,
              instructions,
              ...(googleMaps && apiKey.trim() ? { api_key: apiKey.trim() } : {}),
              ...optionalFields,
            }
          : {
              name, description, instructions,
              ...connectionFields(connection, editing),
              ...(isStdio ? {} : { auth_method: authMethod }),
              ...(isOAuth ? oauthFields(oauth, savedOAuth(editing)) : apiKeyFields(connection, authMethod, apiKey, keyStaysBehind)),
              ...optionalFields,
            };
        await updateTool(editing.id, payload);
        addToast('Tool updated', 'success');
      } else {
        await createTool({
          name, description, instructions,
          ...connectionFields(connection, null),
          deep_agents: deepAgents,
          ...(isStdio ? {} : { auth_method: authMethod }),
          ...(isOAuth ? oauthFields(oauth, savedOAuth(null)) : !isStdio && apiKey ? { api_key: apiKey } : {}),
        });
        addToast('Tool created', 'success');
      }
      setModalOpen(false);
    } catch (err) {
      setSaveError((err as Error).message);
    } finally {
      setSaving(false);
    }
  };

  /** The form stays open, so that nothing typed is lost and a new key can be entered. */
  const handleRemoveKey = async (tool: ToolResponse) => {
    if (!confirm(REMOVE_KEY)) return;
    setSaving(true);
    setSaveError('');
    try {
      await updateTool(tool.id, { api_key: '' });
      setEditing((open) => (open?.id === tool.id ? { ...open, has_api_key: false } : open));
      addToast('Key removed', 'success');
      // The button that had the focus goes away.
      keyFieldRef.current?.querySelector('input')?.focus();
    } catch (err) {
      setSaveError((err as Error).message);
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
        {canBuild && <Button onClick={openCreate}><Plus size={16} /> New Tool</Button>}
      </TopBar>

      <div className="flex-1 flex flex-col md:flex-row overflow-hidden">
        {/* Category sidebar */}
        <aside className="w-full md:w-56 shrink-0 bg-spotify-darkgray border-b md:border-b-0 md:border-r border-spotify-gray flex flex-col">
          <div className="p-3 max-md:pb-1">
            <SearchInput value={search} onChange={setSearch} placeholder="Search tools..." />
          </div>
          <nav className="flex-1 overflow-y-auto py-1 max-md:flex-none max-md:flex max-md:gap-2 max-md:overflow-x-auto max-md:overflow-y-hidden max-md:px-3 max-md:pb-3" data-testid="category-sidebar">
            {groupedTools.map((section) => {
              const sectionActive = section.tools.filter((t) => isToolAuthorized(t)).length;
              return (
                <button
                  key={section.key}
                  type="button"
                  onClick={() => { setChosenCategory(section.key); setSearch(''); }}
                  data-testid={`category-${section.key}`}
                  className={`w-full flex items-center justify-between px-4 py-2.5 text-sm font-medium transition-colors max-md:w-auto max-md:shrink-0 max-md:gap-2 max-md:rounded-full max-md:border max-md:border-spotify-gray max-md:px-3 max-md:py-1.5 max-md:whitespace-nowrap ${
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
        <div className="flex-1 overflow-y-auto p-4 md:p-6">
          {loading && tools.length === 0 ? (
            <div className="flex items-center justify-center h-64">
              <Loader2 className="animate-spin text-spotify-green" size={32} />
            </div>
          ) : !loading && tools.length === 0 ? (
            <div className="flex flex-col items-center justify-center h-64">
              <p className="text-spotify-silver mb-4">No tools registered yet.</p>
              {canBuild && <Button onClick={openCreate}><Plus size={16} /> Create Tool</Button>}
            </div>
          ) : (
            <>
              <div className="flex items-center gap-3 mb-4">
                <h2 className="text-lg font-semibold text-spotify-white">{selectedLabel}</h2>
                <span className="text-xs text-spotify-lightgray">
                  {displayedTools.length} {displayedTools.length === 1 ? 'tool' : 'tools'}
                </span>
              </div>

              {/* relative: the hidden button labels (sr-only) stay inside this box, so the page does not scroll sideways. */}
              <div className="relative overflow-x-auto">
                <table className="table-cards w-full text-sm text-left">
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
                          {canBuild && !t.is_builtin && connectionText(t) && (
                            <span
                              className="block max-w-[180px] truncate text-xs font-mono font-normal text-spotify-lightgray"
                              title={connectionText(t)}
                            >
                              {connectionText(t)}
                            </span>
                          )}
                        </td>
                        <td className="py-3 px-4">
                          {(() => { const b = toolTypeBadge(t); return (
                            <span className={`px-2 py-0.5 rounded-full text-xs whitespace-nowrap ${b.classes}`}>{b.label}</span>
                          ); })()}
                        </td>
                        <td className="py-3 px-4 text-spotify-silver max-w-[200px] truncate">{t.description}</td>
                        <td className="py-3 px-4">
                          {(() => { const b = authBadge(t); return (
                            <span className={`px-2 py-0.5 rounded-full text-xs whitespace-nowrap ${b.classes}`}>{b.label}</span>
                          ); })()}
                        </td>
                        <td className="py-3 px-4">
                          {!t.is_builtin && t.transport !== 'stdio' && t.auth_method === 'oauth' ? (
                            <OAuthConnection tool={t} onChanged={fetchTools} />
                          ) : (
                            <span className={`text-xs ${
                              isToolAuthorized(t) ? 'text-spotify-green' : 'text-spotify-lightgray'
                            }`}>
                              {isToolAuthorized(t) ? 'Authorized' : 'Not Authorized'}
                            </span>
                          )}
                        </td>
                        <td className="py-3 px-4">
                          {/* Two rows of icons in a mid-sized window, so the last ones are not cut off. */}
                          <div className="flex flex-wrap gap-1 max-w-[8.5rem] max-md:max-w-none 2xl:max-w-none 2xl:flex-nowrap 2xl:gap-2">
                            {canBuild && (
                              <Button size="sm" variant="ghost" onClick={() => setTestModalTool(t)} title="Test connection">
                                <Zap size={12} /> <span className="max-2xl:sr-only">Test Connection</span>
                              </Button>
                            )}
                            {canBuild && (
                              <Button size="sm" variant="ghost" onClick={() => navigate(`/tools/${t.id}/instructions`)} title="Instructions Creator">
                                <BookOpen size={12} />
                              </Button>
                            )}
                            {canBuild && (
                              <Button size="sm" variant="ghost" onClick={() => setPlaygroundTool(t)} title="Playground">
                                <FlaskConical size={12} />
                              </Button>
                            )}
                            <Button size="sm" variant="ghost" onClick={() => setHistoryTool(t)} title="Version history"><History size={12} /></Button>
                            {canBuild && (
                              <Button size="sm" variant="ghost" onClick={() => setMemoryTool(t)} title="Tool memories"><Brain size={12} /></Button>
                            )}
                            {canBuild && (
                              <Button size="sm" variant="ghost" onClick={() => openEdit(t)} title="Edit tool"><Edit2 size={12} /></Button>
                            )}
                            {canBuild && !t.is_builtin && (
                              <Button size="sm" variant="ghost" onClick={() => handleDelete(t.id)} title="Delete tool"><Trash2 size={12} /></Button>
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

      <Modal
      open={modalOpen}
      onClose={() => setModalOpen(false)}
      title={editing ? 'Edit Tool' : 'Create Tool'}
      size="large"
      hasUnsavedInput={
        name !== (editing?.name ?? '') || description !== (editing?.description ?? '')
        || instructions !== (editing?.instructions ?? '') || connectionChanged(connection, editing) || !!apiKey
        || Object.keys(oauthFields(oauth, savedOAuth(editing))).length > 0
        || deepAgents !== savedDeepAgents
      }
    >
        <div className="flex flex-col flex-1 min-h-0 gap-4">
          {googleMaps && (
            <div className="flex items-center gap-2 p-3 rounded-lg shrink-0 bg-amber-500/10 border border-amber-500/20">
              <KeyRound size={14} className="text-amber-400 shrink-0" />
              <p id="tool-key-reason" className="text-xs text-amber-400 break-words">
                Needs a Google Maps Platform key with the &ldquo;Maps Experience agent tools&rdquo; API
                (mapstools.googleapis.com) enabled. Google bills requests after the monthly free ones, so set a daily quota.
              </p>
            </div>
          )}
          {isBuiltin && !googleMaps && (
            <div className="flex items-center gap-2 p-3 rounded-lg shrink-0 bg-spotify-green/10 border border-spotify-green/20">
              <Shield size={14} className="text-spotify-green shrink-0" />
              <p className="text-xs text-spotify-green">
                This is a built-in tool. It needs no key. You can edit the description and instructions, and choose
                whether deep agents may use it.
              </p>
            </div>
          )}

          {!isBuiltin && <PasteConfig onFill={handlePaste} />}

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

          <div className="flex flex-col flex-1 min-h-[120px]">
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
              <ConnectionFields value={connection} onChange={setConnection} enterAgain={enterAgain} invalid={problem} />
              {hasAuthMethod && <Select label="Auth Method" value={authMethod} onChange={(e) => setAuthMethod(e.target.value as AuthMethod)}
                options={[
                  { value: 'none', label: 'None' },
                  { value: 'bearer', label: 'Bearer Token' },
                  { value: 'api_key_query', label: 'API Key (query param)' },
                  { value: 'oauth', label: 'OAuth' },
                ]} />}
            </div>
          )}

          {isOAuth && <OAuthFields value={oauth} onChange={setOAuth} hasSavedSecret={!!editing?.has_oauth_client_secret} />}

          {(googleMaps || usesKey) && (
            <div ref={keyFieldRef} className="shrink-0 space-y-2">
              <Input
                label={isBearer ? 'Bearer Token' : 'API Key'}
                type="password"
                placeholder={editing?.has_api_key && !needsKey ? '********' : isBearer ? 'Enter bearer token' : 'Enter API key'}
                value={apiKey}
                onChange={(e) => setApiKey(e.target.value)}
                aria-describedby="tool-key-reason"
              />
              {needsKey && (
                <p id="tool-key-reason" className="text-sm text-spotify-silver break-words">
                  The saved key belongs to {editing?.url}, so it is not sent to another address. Enter the key for the
                  new one, or choose the auth method None.
                </p>
              )}
              {googleMaps && editing?.has_api_key && (
                <Button size="sm" variant="secondary" onClick={() => handleRemoveKey(editing)} disabled={saving}>
                  <Trash2 size={12} /> Remove key
                </Button>
              )}
            </div>
          )}

          {hasAuthMethod && (
            <NameValueRows
              legend="Headers (optional)"
              noun="header"
              rows={connection.headers}
              onChange={(headers) => setConnection({ ...connection, headers })}
              enterAgain={enterAgain}
              invalid={problem}
            />
          )}

          <div className="shrink-0">
            <Toggle
              label="Deep agents may use this tool"
              description="Any user's plan can then use it without a reviewer. A tool that needs a reviewer on any agent is left out, even when this is on."
              checked={deepAgents}
              onChange={setDeepAgents}
              disabled={saving}
            />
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

          <SaveError text={problem?.text ?? saveError} />

          <div className="flex justify-end gap-3 pt-2 shrink-0">
            <Button variant="secondary" onClick={() => setModalOpen(false)}>Cancel</Button>
            <Button onClick={handleSave} disabled={(!isBuiltin && !name.trim()) || saving || needsKey || !!enterAgain}>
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

        <FirstStartNote tool={tool} waiting={status === 'testing'} />

        {status === 'error' && (
          <p role="alert" className="text-sm text-spotify-red break-words">
            <span className="font-medium">The test failed: </span><span>{message}</span>
          </p>
        )}

        {status === 'success' && loadedTools.length > 0 && (
          <div className="border border-spotify-gray rounded-lg overflow-x-auto">
            <table className="table-cards w-full text-sm text-left">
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
        const res = await uploadAttachment(file);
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
              accept={ACCEPTED_DOCUMENTS}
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
                {fileTypeLabel(att)}: {att.original_name}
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

        <FirstStartNote tool={tool} waiting={status === 'running'} />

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
                            <pre className="text-xs text-red-300 bg-red-500/10 rounded p-2 mt-0.5 whitespace-pre-wrap break-words">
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
