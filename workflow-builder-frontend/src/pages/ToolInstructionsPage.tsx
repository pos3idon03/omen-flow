import { useEffect, useState, useCallback } from 'react';
import { useCanBuild } from '../hooks/useRole';
import NeedsBuilderRole from '../components/shared/NeedsBuilderRole';
import { useParams, useNavigate } from 'react-router-dom';
import { useToolStore } from '../stores/toolStore';
import { useUIStore } from '../stores/uiStore';
import {
  listMcpTools,
  getMcpToolSchema,
  invokeMcpTool,
  prettifyInstructions,
  draftInstructions,
} from '../api/tools';
import TopBar from '../components/layout/TopBar';
import Button from '../components/shared/Button';
import Modal from '../components/shared/Modal';
import FirstStartNote from '../components/tools/FirstStartNote';
import CollapsibleJson from '../components/shared/CollapsibleJson';
import {
  ArrowLeft,
  Loader2,
  List,
  Play,
  FileJson,
  PlusCircle,
  Sparkles,
  Wand2,
  Save,
} from 'lucide-react';
import type { McpToolInfo, ToolResponse, ToolSchemaResponse } from '../types/tool';

type OutputKind = 'tools' | 'schema' | 'invoke';

interface OutputEntry {
  kind: OutputKind;
  label: string;
  data: unknown;
}

export default function ToolInstructionsPage() {
  const { id } = useParams<{ id: string }>();
  const navigate = useNavigate();
  const addToast = useUIStore((s) => s.addToast);
  const tools = useToolStore((s) => s.tools);
  const fetchTools = useToolStore((s) => s.fetchTools);
  const updateTool = useToolStore((s) => s.updateTool);

  const canBuild = useCanBuild();
  const [tool, setTool] = useState<ToolResponse | null>(null);

  // MCP explorer state
  const [mcpTools, setMcpTools] = useState<McpToolInfo[]>([]);
  const [selectedTool, setSelectedTool] = useState<string | null>(null);
  const [schema, setSchema] = useState<ToolSchemaResponse | null>(null);
  const [invokeInput, setInvokeInput] = useState('{}');
  const [output, setOutput] = useState<OutputEntry | null>(null);
  const [loading, setLoading] = useState<string | null>(null);

  // Skill editor state
  const [skillText, setSkillText] = useState('');

  // Prettify modal state
  const [prettifyOpen, setPrettifyOpen] = useState(false);
  const [prettifyResult, setPrettifyResult] = useState('');
  const [prettifying, setPrettifying] = useState(false);
  /** The review is of a draft from the tools of the server, not of the skill text made tidy. */
  const [drafted, setDrafted] = useState(false);

  // Saving state
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    if (!tools.length) fetchTools();
  }, [tools.length, fetchTools]);

  useEffect(() => {
    if (id && tools.length) {
      const found = tools.find((t) => t.id === id);
      if (found) {
        setTool(found);
        if (found.instructions) setSkillText(found.instructions);
      }
    }
  }, [id, tools]);

  const handleListTools = useCallback(async () => {
    if (!id) return;
    setLoading('list');
    try {
      const res = await listMcpTools(id);
      setMcpTools(res.tools);
      setOutput({
        kind: 'tools',
        label: 'Available MCP Tools',
        data: res.tools,
      });
      setSelectedTool(null);
      setSchema(null);
    } catch (err) {
      addToast((err as Error).message, 'error');
    } finally {
      setLoading(null);
    }
  }, [id, addToast]);

  const handleSelectTool = useCallback(
    async (toolName: string) => {
      if (!id) return;
      setSelectedTool(toolName);
      setLoading('schema');
      try {
        const res = await getMcpToolSchema(id, toolName);
        setSchema(res);
        setOutput({
          kind: 'schema',
          label: `Schema: ${toolName}`,
          data: res,
        });
        setInvokeInput(
          JSON.stringify(buildDefaultInput(res.input_schema), null, 2),
        );
      } catch (err) {
        addToast((err as Error).message, 'error');
      } finally {
        setLoading(null);
      }
    },
    [id, addToast],
  );

  const handleInvoke = useCallback(async () => {
    if (!id || !selectedTool) return;
    setLoading('invoke');
    try {
      const parsed = JSON.parse(invokeInput);
      const res = await invokeMcpTool(id, selectedTool, parsed);
      setOutput({
        kind: 'invoke',
        label: `Result: ${selectedTool}`,
        data: res,
      });
      if (!res.success) {
        addToast(res.error ?? 'Invocation failed', 'error');
      }
    } catch (err) {
      addToast((err as Error).message, 'error');
    } finally {
      setLoading(null);
    }
  }, [id, selectedTool, invokeInput, addToast]);

  const handleAddToSkill = useCallback(() => {
    if (!output) return;
    const text = formatOutputForSkill(output, invokeInput, selectedTool);
    const block = `${text}\n\n---------------------------------`;
    setSkillText((prev) => (prev ? `${prev}\n\n${block}` : block));
    addToast('Added to skill text', 'success');
  }, [output, invokeInput, selectedTool, addToast]);

  const handlePrettifyStart = useCallback(async () => {
    if (!id) return;
    setPrettifying(true);
    try {
      const res = await prettifyInstructions(id, skillText, mcpTools);
      setPrettifyResult(res.formatted_text);
    } catch (err) {
      addToast((err as Error).message, 'error');
    } finally {
      setPrettifying(false);
    }
  }, [id, skillText, mcpTools, addToast]);

  const handleDraft = useCallback(async () => {
    if (!id) return;
    setDrafted(true);
    setPrettifyResult('');
    setPrettifyOpen(true);
    setPrettifying(true);
    try {
      const res = await draftInstructions(id);
      setPrettifyResult(res.formatted_text);
    } catch (err) {
      addToast((err as Error).message, 'error');
      setPrettifyOpen(false);
    } finally {
      setPrettifying(false);
    }
  }, [id, addToast]);

  const handleUpdateInstructions = useCallback(
    async (text: string) => {
      if (!id) return;
      setSaving(true);
      try {
        await updateTool(id, { instructions: text });
        addToast('Instructions updated', 'success');
        setPrettifyOpen(false);
      } catch (err) {
        addToast((err as Error).message, 'error');
      } finally {
        setSaving(false);
      }
    },
    [id, updateTool, addToast],
  );

  if (!tool) {
    return (
      <div className="flex items-center justify-center h-full">
        <Loader2 className="animate-spin text-spotify-green" size={32} />
      </div>
    );
  }

  return (
    <>
      <TopBar title={`Instructions Creator — ${tool.name}`}>
        <Button variant="ghost" size="sm" onClick={() => navigate('/tools')}>
          <ArrowLeft size={16} /> Back to Tools
        </Button>
      </TopBar>

      <div className="flex-1 overflow-y-auto flex flex-col">
        {/* ── Top 2/3: MCP Explorer ─────────────────────────── */}
        {canBuild && (
          <section className="flex-[2] min-h-0 flex flex-col border-b border-spotify-gray p-6 gap-4 overflow-hidden">
            <div className="flex items-center gap-3">
              <Button
                size="sm"
                onClick={handleListTools}
                disabled={loading === 'list'}
              >
                {loading === 'list' ? (
                  <Loader2 size={14} className="animate-spin" />
                ) : (
                  <List size={14} />
                )}
                List Tools
              </Button>
              {mcpTools.length > 0 && (
                <span className="text-xs text-spotify-silver">
                  {mcpTools.length} tool(s) discovered
                </span>
              )}
              <FirstStartNote tool={tool} waiting={loading !== null} />
            </div>

            <div className="flex-1 min-h-0 grid grid-cols-1 md:grid-cols-3 gap-4 md:overflow-hidden">
              {/* Left panel: tool list */}
              <div className="md:col-span-1 max-md:max-h-64 overflow-y-auto rounded-lg border border-spotify-gray bg-spotify-black/40 p-2">
                {mcpTools.length === 0 ? (
                  <p className="text-xs text-spotify-silver p-3 text-center">
                    Click "List Tools" to discover available MCP tools.
                  </p>
                ) : (
                  <ul className="space-y-1">
                    {mcpTools.map((t) => (
                      <li key={t.name}>
                        <button
                          onClick={() => handleSelectTool(t.name)}
                          className={`w-full text-left px-3 py-2 rounded-lg text-xs transition-colors ${
                            selectedTool === t.name
                              ? 'bg-spotify-green/20 text-spotify-green'
                              : 'text-spotify-silver hover:bg-spotify-gray/60 hover:text-spotify-white'
                          }`}
                        >
                          <span className="font-semibold block truncate">
                            {t.name}
                          </span>
                          <span className="block text-[10px] opacity-70 truncate">
                            {t.description}
                          </span>
                        </button>
                      </li>
                    ))}
                  </ul>
                )}
              </div>

              {/* Right panel: schema / invoke / output */}
              <div className="md:col-span-2 flex flex-col gap-3 md:overflow-hidden">
                {/* Schema display */}
                {schema && selectedTool && (
                  <div className="rounded-lg border border-spotify-gray bg-spotify-black/40 p-4 overflow-y-auto flex-1 min-h-0">
                    <h3 className="text-xs font-bold text-spotify-white mb-1 flex items-center gap-1">
                      <FileJson size={12} /> Input Schema — {schema.tool_name}
                    </h3>
                    <p className="text-[10px] text-spotify-silver mb-2">
                      {schema.description}
                    </p>
                    <div className="bg-spotify-black rounded p-3 overflow-auto max-h-48">
                      <CollapsibleJson data={schema.input_schema} defaultExpanded={2} />
                    </div>

                    <h3 className="text-xs font-bold text-spotify-white mt-4 mb-1">
                      Input
                    </h3>
                    <textarea
                      value={invokeInput}
                      onChange={(e) => setInvokeInput(e.target.value)}
                      className="spotify-input w-full resize-y min-h-[60px] text-xs font-mono"
                      rows={4}
                    />
                    <div className="mt-2">
                      <Button
                        size="sm"
                        onClick={handleInvoke}
                        disabled={loading === 'invoke'}
                      >
                        {loading === 'invoke' ? (
                          <Loader2 size={14} className="animate-spin" />
                        ) : (
                          <Play size={14} />
                        )}
                        Trigger Tool
                      </Button>
                    </div>
                  </div>
                )}

                {/* Output display */}
                {output && (
                  <div className="rounded-lg border border-spotify-gray bg-spotify-black/40 p-4 overflow-y-auto flex-1 min-h-0">
                    <div className="flex items-center justify-between mb-2">
                      <h3 className="text-xs font-bold text-spotify-white">
                        {output.label}
                      </h3>
                    </div>
                    <div className="bg-spotify-black rounded p-3 overflow-auto max-h-64">
                      <CollapsibleJson data={output.data} defaultExpanded={2} />
                    </div>
                    <div className="flex justify-end mt-2">
                      <Button size="sm" variant="ghost" onClick={handleAddToSkill}>
                        <PlusCircle size={14} /> Add text to skill
                      </Button>
                    </div>
                  </div>
                )}

                {!schema && !output && (
                  <div className="flex items-center justify-center flex-1 text-xs text-spotify-silver">
                    Select a tool on the left to view its schema and trigger it.
                  </div>
                )}
              </div>
            </div>
          </section>
        )}

        {/* ── Bottom 1/3: Skill Text Editor ────────────────── */}
        <section className="flex-[1] min-h-0 flex flex-col p-6 gap-3">
          <h2 className="text-sm font-bold text-spotify-white">Skill Text</h2>
          <textarea
            value={skillText}
            onChange={(e) => setSkillText(e.target.value)}
            readOnly={!canBuild}
            aria-label="Skill text"
            placeholder={canBuild ? 'Accumulated skill text will appear here. You can also type or paste directly.' : 'No skill text yet.'}
            className="spotify-input w-full flex-1 min-h-[100px] resize-y text-xs font-mono"
          />
          {canBuild ? (
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2">
                <Button
                  size="sm"
                  variant="secondary"
                  onClick={() => { setDrafted(false); setPrettifyOpen(true); }}
                  disabled={!skillText.trim()}
                >
                  <Sparkles size={14} /> Prettify Skill
                </Button>
                <Button
                  size="sm"
                  variant="secondary"
                  onClick={handleDraft}
                  disabled={prettifying}
                  title="Write a first version from the names, descriptions and inputs of the server's tools"
                >
                  <Wand2 size={14} /> Draft from the tools
                </Button>
              </div>
              <Button
                size="sm"
                onClick={() => handleUpdateInstructions(skillText)}
                disabled={saving || !skillText.trim()}
              >
                {saving ? (
                  <Loader2 size={14} className="animate-spin" />
                ) : (
                  <Save size={14} />
                )}
                Update Instructions
              </Button>
            </div>
          ) : (
            <NeedsBuilderRole />
          )}
        </section>
      </div>

      {/* ── Prettify Modal ─────────────────────────────────── */}
      <Modal
        open={prettifyOpen}
        onClose={() => setPrettifyOpen(false)}
        title={drafted ? 'Draft from the tools' : 'Prettify Skill'}
        size="large"
      >
        <div className="flex flex-col gap-4">
          {!prettifyResult && !prettifying && (
            <div className="flex flex-col items-center gap-3 py-6">
              <p className="text-sm text-spotify-silver text-center">
                The LLM will take your raw skill text and format it into a
                structured instructions document with capabilities, tool
                selection guide, best practices, and example sequences.
              </p>
              <Button onClick={handlePrettifyStart}>
                <Sparkles size={16} /> Start
              </Button>
            </div>
          )}

          {prettifying && (
            <div className="flex items-center justify-center py-12">
              <Loader2 className="animate-spin text-spotify-green" size={32} />
              <span className="ml-3 text-sm text-spotify-silver">
                {drafted ? 'Reading the tools and drafting...' : 'Formatting with LLM...'}
              </span>
            </div>
          )}

          {prettifyResult && !prettifying && (
            <>
              <textarea
                value={prettifyResult}
                onChange={(e) => setPrettifyResult(e.target.value)}
                className="spotify-input w-full min-h-[300px] resize-y text-xs font-mono"
              />
              <div className="flex justify-end">
                <Button
                  onClick={() => handleUpdateInstructions(prettifyResult)}
                  disabled={saving}
                >
                  {saving ? (
                    <Loader2 size={14} className="animate-spin" />
                  ) : (
                    <Save size={14} />
                  )}
                  Update Instructions
                </Button>
              </div>
            </>
          )}
        </div>
      </Modal>
    </>
  );
}

function buildDefaultInput(
  schema: Record<string, unknown>,
): Record<string, unknown> {
  const props = (schema as { properties?: Record<string, { type?: string }> })
    .properties;
  if (!props) return {};
  const result: Record<string, unknown> = {};
  for (const [key, val] of Object.entries(props)) {
    if (val.type === 'string') result[key] = '';
    else if (val.type === 'number' || val.type === 'integer') result[key] = 0;
    else if (val.type === 'boolean') result[key] = false;
    else if (val.type === 'array') result[key] = [];
    else if (val.type === 'object') result[key] = {};
    else result[key] = null;
  }
  return result;
}

function formatOutputForSkill(entry: OutputEntry, invokeInput?: string, toolName?: string | null): string {
  if (entry.kind === 'tools') {
    const tools = entry.data as McpToolInfo[];
    const lines = tools.map((t) => `- **${t.name}**: ${t.description}`);
    return `## Available Tools\n${lines.join('\n')}`;
  }
  if (entry.kind === 'schema') {
    const s = entry.data as ToolSchemaResponse;
    return (
      `## Schema: ${s.tool_name}\n` +
      `${s.description}\n\n` +
      `Input schema:\n\`\`\`json\n${JSON.stringify(s.input_schema, null, 2)}\n\`\`\``
    );
  }
  if (entry.kind === 'invoke') {
    const r = entry.data as { success: boolean; result: unknown; error: string | null };
    const header = toolName ? `## Tool: ${toolName}\n\n` : '';
    const inputBlock = invokeInput
      ? `### Invocation Input\n\`\`\`json\n${invokeInput}\n\`\`\`\n\n`
      : '';
    if (r.success) {
      return (
        header + inputBlock +
        `### Invocation Output\n` +
        `\`\`\`json\n${JSON.stringify(r.result, null, 2)}\n\`\`\``
      );
    }
    return `${header}${inputBlock}### Invocation Error\n${r.error}`;
  }
  return JSON.stringify(entry.data, null, 2);
}
