import { useCallback, useEffect, useRef, useState } from 'react';
import {
  Send, Loader2, AlertCircle, User, Bot, ChevronDown, ChevronUp,
  Trash2, StopCircle, Paperclip, X, Wrench, BookOpen,
} from 'lucide-react';
import { useCanBuild } from '../hooks/useRole';
import Button from '../components/shared/Button';
import Select from '../components/shared/Select';
import ChatMarkdown from '../components/shared/ChatMarkdown';
import MessageAttachments from '../components/shared/MessageAttachments';
import { useLLMStore } from '../stores/llmStore';
import { useLLMCompareStore, type ChatMessage, type ToolCallEntry } from '../stores/llmCompareStore';
import { usePromptStore } from '../stores/promptStore';
import { useToolStore } from '../stores/toolStore';
import { uploadAttachment } from '../api/execution';
import { TOOL_CATEGORIES, ALL_CATEGORIZED_TOOLS } from '../types/tool';
import type { PromptResponse } from '../types/prompt';

const NON_CHAT_TYPES = new Set(['embedding', 'image_generation', 'ocr']);

const ACCEPTED_TYPES = [
  'image/jpeg', 'image/png', 'image/gif', 'image/webp',
  'application/pdf',
  'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
  'application/vnd.ms-excel',
  'application/vnd.openxmlformats-officedocument.presentationml.presentation',
  'application/vnd.ms-powerpoint',
  'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
  'application/msword',
];
const ACCEPT_STRING = ACCEPTED_TYPES.join(',');

function constructPromptText(p: PromptResponse): string {
  const parts: string[] = [];
  if (p.role) parts.push(`Role: ${p.role}`);
  if (p.task) parts.push(`Task: ${p.task}`);
  if (p.constraints) parts.push(`Constraints: ${p.constraints}`);
  if (p.structure) parts.push(`Output Structure: ${p.structure}`);
  if (p.examples) parts.push(`Examples: ${p.examples}`);
  return parts.join('\n\n');
}

function fileTypeLabel(mime: string): string {
  if (mime.startsWith('image/')) return 'Image';
  if (mime.includes('pdf')) return 'PDF';
  if (mime.includes('spreadsheet') || mime.includes('excel')) return 'Excel';
  if (mime.includes('presentation') || mime.includes('powerpoint')) return 'PowerPoint';
  if (mime.includes('wordprocessingml') || mime === 'application/msword') return 'Word';
  return 'File';
}

// ---------------------------------------------------------------------------
// Tool call collapsible block
// ---------------------------------------------------------------------------

/** The longest answer of a tool, in characters, that is shown without opening its block. */
const SHORT_RESULT = 300;

function ToolCallBlock({ tc }: { tc: ToolCallEntry }) {
  const [open, setOpen] = useState(false);
  // In sight without a click, as it may say why the tool was not run.
  const isShort = tc.result !== undefined && tc.result.length <= SHORT_RESULT;
  return (
    <div className="my-1.5 rounded-lg border border-spotify-gray/50 bg-spotify-black/30 text-xs overflow-hidden">
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
        className="w-full flex items-center gap-2 px-2.5 py-1.5 text-left hover:bg-spotify-gray/20 transition-colors"
      >
        <Wrench size={11} className="text-spotify-green shrink-0" />
        <span className="font-medium text-spotify-white truncate">{tc.name}</span>
        {tc.result !== undefined ? (
          <span className="ml-auto text-[10px] text-spotify-lightgray">answered</span>
        ) : (
          <Loader2 size={10} className="ml-auto animate-spin text-spotify-green" />
        )}
        {open ? <ChevronUp size={10} /> : <ChevronDown size={10} />}
      </button>
      {(open || isShort) && (
        <div className="px-2.5 pb-2 space-y-1.5 border-t border-spotify-gray/30 pt-1.5">
          {open && (
            <div>
              <span className="text-[10px] text-spotify-lightgray uppercase tracking-wide">Arguments</span>
              <pre className="bg-spotify-black/50 rounded p-1.5 mt-0.5 overflow-x-auto text-[10px] text-spotify-silver">
                {JSON.stringify(tc.args, null, 2)}
              </pre>
            </div>
          )}
          {tc.result !== undefined && (
            <div>
              <span className="text-[10px] text-spotify-lightgray uppercase tracking-wide">Result</span>
              <pre className="bg-spotify-black/50 rounded p-1.5 mt-0.5 text-spotify-silver whitespace-pre-wrap break-words max-h-[120px] overflow-y-auto">
                {tc.result}
              </pre>
            </div>
          )}
        </div>
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Message bubble
// ---------------------------------------------------------------------------

function MessageBubble({ msg, waiting }: { msg: ChatMessage; waiting: boolean }) {
  const isEmpty = msg.role === 'assistant' && !msg.content && !msg.toolCalls?.length;
  if (isEmpty && !waiting) return null;
  const isUser = msg.role === 'user';
  return (
    <div className={`flex gap-2.5 ${isUser ? 'justify-end' : 'justify-start'}`}>
      {!isUser && (
        <div className="w-7 h-7 rounded-full bg-spotify-green/20 flex items-center justify-center shrink-0 mt-0.5">
          <Bot size={14} className="text-spotify-green" />
        </div>
      )}
      <div
        className={`rounded-xl px-3.5 py-2.5 max-w-[90%] ${
          isUser
            ? 'bg-spotify-green/20 text-spotify-white'
            : 'bg-spotify-darkgray text-spotify-white'
        }`}
      >
        {isUser && msg.attachments && msg.attachments.length > 0 && (
          <MessageAttachments attachments={msg.attachments} />
        )}
        {isUser ? (
          <p className="text-sm whitespace-pre-wrap">{msg.content}</p>
        ) : msg.content || msg.toolCalls?.length ? (
          <>
            {msg.content && <ChatMarkdown content={msg.content} />}
            {msg.toolCalls?.map((tc, i) => (
              <ToolCallBlock key={i} tc={tc} />
            ))}
          </>
        ) : (
          <span className="inline-flex items-center gap-1 text-xs text-spotify-silver">
            <Loader2 size={12} className="animate-spin" /> Generating…
          </span>
        )}
      </div>
      {isUser && (
        <div className="w-7 h-7 rounded-full bg-spotify-gray flex items-center justify-center shrink-0 mt-0.5">
          <User size={14} className="text-spotify-silver" />
        </div>
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Compare column
// ---------------------------------------------------------------------------

function CompareColumn({ slotIndex }: { slotIndex: number }) {
  const slot = useLLMCompareStore((s) => s.slots[slotIndex]);
  const setConfig = useLLMCompareStore((s) => s.setConfig);
  const configs = useLLMStore((s) => s.configs);
  const scrollRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (scrollRef.current) {
      scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
    }
  }, [slot.messages]);

  const chatConfigs = configs.filter((c) => !NON_CHAT_TYPES.has(c.type));

  const options = [
    { value: '', label: 'Select a model…' },
    ...chatConfigs.map((c) => ({
      value: c.id,
      label: `${c.vendor_name} / ${c.name}`,
    })),
  ];

  const selectedConfig = chatConfigs.find((c) => c.id === slot.configId);

  return (
    <div className="flex flex-col bg-spotify-darkgray rounded-xl border border-spotify-gray overflow-hidden min-h-0">
      <div className="p-3 border-b border-spotify-gray shrink-0">
        <Select
          value={slot.configId}
          onChange={(e) => setConfig(slotIndex, e.target.value)}
          options={options}
          disabled={slot.streaming}
        />
        {selectedConfig && (
          <p className="text-xs text-spotify-lightgray mt-1.5">
            Type: {selectedConfig.type} · Temp: {selectedConfig.temperature} · Max tokens: {selectedConfig.max_tokens}
          </p>
        )}
      </div>

      <div ref={scrollRef} className="flex-1 overflow-y-auto p-3 space-y-3 min-h-[200px]">
        {slot.messages.length === 0 && !slot.error && (
          <div className="flex flex-col items-center justify-center h-full text-spotify-lightgray">
            <Bot size={32} className="mb-2 opacity-40" />
            <p className="text-sm">Select a model and send a query</p>
          </div>
        )}
        {slot.messages.map((msg, i) => (
          <MessageBubble key={i} msg={msg} waiting={slot.streaming && i === slot.messages.length - 1} />
        ))}
      </div>

      {slot.error && (
        <div role="alert" className="mx-3 mb-3 p-2.5 rounded-lg bg-red-500/10 border border-red-500/30 flex items-start gap-2">
          <AlertCircle size={14} className="text-red-400 shrink-0 mt-0.5" />
          <p className="text-xs text-spotify-red">{slot.error}</p>
        </div>
      )}

      {slot.streaming && (
        <div className="px-3 pb-2 shrink-0">
          <div className="flex items-center gap-1.5 text-xs text-spotify-green">
            <Loader2 size={12} className="animate-spin" />
            Streaming…
          </div>
        </div>
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Tool selector panel
// ---------------------------------------------------------------------------

function ToolSelectorPanel() {
  const tools = useToolStore((s) => s.tools);
  const toolIds = useLLMCompareStore((s) => s.toolIds);
  const toggleTool = useLLMCompareStore((s) => s.toggleTool);
  const anyStreaming = useLLMCompareStore((s) => s.slots.some((slot) => slot.streaming));

  const categorized = TOOL_CATEGORIES.map((cat) => ({
    ...cat,
    tools: tools.filter((t) => cat.tools.includes(t.source_tool)),
  })).filter((cat) => cat.tools.length > 0);

  const customTools = tools.filter((t) => !ALL_CATEGORIZED_TOOLS.has(t.source_tool));

  return (
    <div className="max-h-[240px] overflow-y-auto space-y-2">
      {categorized.map((cat) => (
        <div key={cat.key}>
          <p className="text-[10px] uppercase tracking-wider text-spotify-lightgray mb-1">{cat.label}</p>
          <div className="flex flex-wrap gap-1.5">
            {cat.tools.map((tool) => {
              const checked = toolIds.includes(tool.id);
              return (
                <label
                  key={tool.id}
                  className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs cursor-pointer transition-colors border ${
                    checked
                      ? 'bg-spotify-green/20 border-spotify-green/40 text-spotify-white'
                      : 'bg-spotify-black/30 border-spotify-gray/40 text-spotify-silver hover:border-spotify-gray'
                  } ${anyStreaming ? 'opacity-50 pointer-events-none' : ''}`}
                >
                  <input
                    type="checkbox"
                    checked={checked}
                    onChange={() => toggleTool(tool.id)}
                    disabled={anyStreaming}
                    className="sr-only"
                  />
                  <Wrench size={10} className="shrink-0" />
                  {tool.name}
                </label>
              );
            })}
          </div>
        </div>
      ))}
      {customTools.length > 0 && (
        <div>
          <p className="text-[10px] uppercase tracking-wider text-spotify-lightgray mb-1">Custom</p>
          <div className="flex flex-wrap gap-1.5">
            {customTools.map((tool) => {
              const checked = toolIds.includes(tool.id);
              return (
                <label
                  key={tool.id}
                  className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs cursor-pointer transition-colors border ${
                    checked
                      ? 'bg-spotify-green/20 border-spotify-green/40 text-spotify-white'
                      : 'bg-spotify-black/30 border-spotify-gray/40 text-spotify-silver hover:border-spotify-gray'
                  } ${anyStreaming ? 'opacity-50 pointer-events-none' : ''}`}
                >
                  <input
                    type="checkbox"
                    checked={checked}
                    onChange={() => toggleTool(tool.id)}
                    disabled={anyStreaming}
                    className="sr-only"
                  />
                  <Wrench size={10} className="shrink-0" />
                  {tool.name}
                </label>
              );
            })}
          </div>
        </div>
      )}
      {tools.length === 0 && (
        <p className="text-xs text-spotify-lightgray">No tools available.</p>
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Main page
// ---------------------------------------------------------------------------

export default function LLMComparePage() {
  const canBuild = useCanBuild();
  const [query, setQuery] = useState('');
  const [showPrompt, setShowPrompt] = useState(false);
  const [showTools, setShowTools] = useState(false);
  const [uploading, setUploading] = useState(false);
  const fileInputRef = useRef<HTMLInputElement>(null);

  const sendQuery = useLLMCompareStore((s) => s.sendQuery);
  const stopAll = useLLMCompareStore((s) => s.stopAll);
  const clearAll = useLLMCompareStore((s) => s.clearAll);
  const systemPrompt = useLLMCompareStore((s) => s.systemPrompt);
  const setSystemPrompt = useLLMCompareStore((s) => s.setSystemPrompt);
  const promptId = useLLMCompareStore((s) => s.promptId);
  const setPromptId = useLLMCompareStore((s) => s.setPromptId);
  const attachments = useLLMCompareStore((s) => s.attachments);
  const addAttachment = useLLMCompareStore((s) => s.addAttachment);
  const removeAttachment = useLLMCompareStore((s) => s.removeAttachment);
  const toolIds = useLLMCompareStore((s) => s.toolIds);
  const anyStreaming = useLLMCompareStore((s) => s.slots.some((slot) => slot.streaming));

  const fetchConfigs = useLLMStore((s) => s.fetchConfigs);
  const loading = useLLMStore((s) => s.loading);
  const fetchPrompts = usePromptStore((s) => s.fetchPrompts);
  const prompts = usePromptStore((s) => s.prompts);
  const fetchTools = useToolStore((s) => s.fetchTools);

  useEffect(() => {
    fetchConfigs();
    fetchPrompts();
    fetchTools();
  }, [fetchConfigs, fetchPrompts, fetchTools]);

  const handlePromptSelect = useCallback(
    (id: string) => {
      setPromptId(id);
      if (id) {
        const selected = prompts.find((p) => p.id === id);
        if (selected) {
          setSystemPrompt(constructPromptText(selected));
        }
      } else {
        setSystemPrompt('');
      }
    },
    [prompts, setPromptId, setSystemPrompt],
  );

  const handleUpload = useCallback(
    async (files: FileList | null) => {
      if (!files || files.length === 0) return;
      setUploading(true);
      try {
        for (const file of Array.from(files)) {
          const res = await uploadAttachment(file);
          addAttachment(res.attachment);
        }
      } catch {
        /* upload error is swallowed for now */
      } finally {
        setUploading(false);
        if (fileInputRef.current) fileInputRef.current.value = '';
      }
    },
    [addAttachment],
  );

  const handleSend = () => {
    const trimmed = query.trim();
    if (!trimmed) return;
    sendQuery(trimmed);
    setQuery('');
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      handleSend();
    }
  };

  const isCustomPrompt = !promptId;

  if (!canBuild) {
    return (
      <div className="p-6 space-y-3">
        <h1 className="text-xl font-display font-bold text-spotify-white tracking-wide">LLM Compare</h1>
        <p className="text-sm text-spotify-silver">Comparing models needs the Builder role.</p>
      </div>
    );
  }

  return (
    <div className="flex flex-col h-full overflow-hidden p-6 gap-4">
      {/* --- Header controls --- */}
      <div className="shrink-0 space-y-3">
        <div className="flex items-center justify-between">
          <h1 className="text-xl font-display font-bold text-spotify-white tracking-wide">
            LLM Compare
          </h1>
          <div className="flex items-center gap-2">
            <Button variant="ghost" size="sm" onClick={() => setShowPrompt((v) => !v)}>
              {showPrompt ? <ChevronUp size={14} /> : <ChevronDown size={14} />}
              <BookOpen size={14} />
              Prompt
            </Button>
            <Button variant="ghost" size="sm" onClick={() => setShowTools((v) => !v)}>
              {showTools ? <ChevronUp size={14} /> : <ChevronDown size={14} />}
              <Wrench size={14} />
              Tools{toolIds.length > 0 && ` (${toolIds.length})`}
            </Button>
            <Button variant="ghost" size="sm" onClick={clearAll} disabled={anyStreaming}>
              <Trash2 size={14} />
              Clear
            </Button>
          </div>
        </div>

        {/* Prompt panel */}
        {showPrompt && (
          <div className="space-y-2 p-3 rounded-lg bg-spotify-darkgray border border-spotify-gray">
            <Select
              label="Prompt Source"
              value={promptId}
              onChange={(e) => handlePromptSelect(e.target.value)}
              options={[
                { value: '', label: 'Custom (type below)' },
                ...prompts.map((p) => ({ value: p.id, label: p.name })),
              ]}
              disabled={anyStreaming}
            />
            <textarea
              value={systemPrompt}
              onChange={(e) => {
                setSystemPrompt(e.target.value);
                if (promptId) setPromptId('');
              }}
              placeholder="System prompt applied to all models…"
              className="spotify-input w-full resize-y min-h-[60px] text-sm"
              readOnly={!isCustomPrompt}
              disabled={anyStreaming}
            />
          </div>
        )}

        {/* Tools panel */}
        {showTools && (
          <div className="p-3 rounded-lg bg-spotify-darkgray border border-spotify-gray">
            <ToolSelectorPanel />
          </div>
        )}

        {/* Attachment chips */}
        {attachments.length > 0 && (
          <div className="flex flex-wrap gap-1.5">
            {attachments.map((att, i) => (
              <span
                key={i}
                className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs bg-spotify-darkgray border border-spotify-gray text-spotify-silver"
              >
                {fileTypeLabel(att.mime_type)}:
                <span className="truncate max-w-[120px]">{att.original_name}</span>
                <button
                  type="button"
                  onClick={() => removeAttachment(i)}
                  className="text-spotify-lightgray hover:text-spotify-white"
                >
                  <X size={12} />
                </button>
              </span>
            ))}
          </div>
        )}

        {/* Query input row */}
        <div className="flex gap-2 items-end">
          <input
            ref={fileInputRef}
            type="file"
            accept={ACCEPT_STRING}
            multiple
            className="hidden"
            onChange={(e) => handleUpload(e.target.files)}
          />
          <button
            type="button"
            onClick={() => fileInputRef.current?.click()}
            disabled={anyStreaming || uploading}
            className="shrink-0 p-2.5 rounded-lg text-spotify-silver hover:text-spotify-white hover:bg-spotify-gray/50 transition-colors disabled:opacity-50"
            title="Attach files"
          >
            {uploading ? <Loader2 size={18} className="animate-spin" /> : <Paperclip size={18} />}
          </button>
          <textarea
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            onKeyDown={handleKeyDown}
            placeholder="Type your query and press Enter to send to all selected models…"
            className="spotify-input flex-1 resize-none text-sm min-h-[44px] max-h-[120px]"
            rows={1}
            disabled={loading}
          />
          {anyStreaming ? (
            <Button variant="danger" size="md" onClick={stopAll} className="shrink-0">
              <StopCircle size={16} />
              Stop
            </Button>
          ) : (
            <Button
              variant="primary"
              size="md"
              onClick={handleSend}
              disabled={!query.trim() || loading}
              className="shrink-0"
            >
              <Send size={16} />
              Send
            </Button>
          )}
        </div>
      </div>

      {/* --- Model columns --- */}
      <div className="flex-1 grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4 min-h-0 overflow-hidden">
        <CompareColumn slotIndex={0} />
        <CompareColumn slotIndex={1} />
        <CompareColumn slotIndex={2} />
      </div>
    </div>
  );
}
