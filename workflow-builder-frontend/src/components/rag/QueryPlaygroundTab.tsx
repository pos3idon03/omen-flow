import { useState, useRef, useEffect } from 'react';
import type { RAGStoreDetail, RAGQueryResult } from '../../types/rag';
import { useUIStore } from '../../stores/uiStore';
import * as ragApi from '../../api/rag';
import Button from '../shared/Button';
import ChatMarkdown from '../shared/ChatMarkdown';
import {
  Send,
  Loader2,
  Trash2,
  ChevronDown,
  ChevronUp,
  Database,
  GitBranch,
} from 'lucide-react';

interface Props {
  store: RAGStoreDetail;
}

interface ChatMessage {
  id: string;
  role: 'user' | 'assistant';
  content: string;
  context?: RAGQueryResult;
  loading?: boolean;
}

export default function QueryPlaygroundTab({ store }: Props) {
  const addToast = useUIStore((s) => s.addToast);

  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [input, setInput] = useState('');
  const [querying, setQuerying] = useState(false);

  const isGraphMode = store.mode === 'graph';
  const [useGraph, setUseGraph] = useState(isGraphMode);
  const [useVector, setUseVector] = useState(true);
  const [topK, setTopK] = useState(5);

  const scrollRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);

  const isReady = store.status === 'ready';

  useEffect(() => {
    if (scrollRef.current) {
      scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
    }
  }, [messages]);

  const handleSend = async () => {
    const trimmed = input.trim();
    if (!trimmed || querying || !isReady) return;

    const userMsg: ChatMessage = {
      id: crypto.randomUUID(),
      role: 'user',
      content: trimmed,
    };

    const loadingMsg: ChatMessage = {
      id: crypto.randomUUID(),
      role: 'assistant',
      content: '',
      loading: true,
    };

    setMessages((prev) => [...prev, userMsg, loadingMsg]);
    setInput('');
    setQuerying(true);

    try {
      const result = await ragApi.queryRAG(store.id, {
        query: trimmed,
        top_k: topK,
        use_graph: isGraphMode && useGraph,
        use_vector: useVector,
      });

      setMessages((prev) =>
        prev.map((m) =>
          m.id === loadingMsg.id
            ? { ...m, content: result.answer, context: result, loading: false }
            : m,
        ),
      );
    } catch (err) {
      setMessages((prev) =>
        prev.map((m) =>
          m.id === loadingMsg.id
            ? { ...m, content: 'Failed to get a response. Please try again.', loading: false }
            : m,
        ),
      );
      addToast((err as Error).message, 'error');
    } finally {
      setQuerying(false);
      inputRef.current?.focus();
    }
  };

  const handleClear = () => {
    setMessages([]);
    setInput('');
    inputRef.current?.focus();
  };

  const handleKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      handleSend();
    }
  };

  return (
    <div className="flex flex-col h-[calc(100vh-220px)]">
      {/* Controls bar */}
      <div className="flex items-center gap-4 mb-4 pb-3 border-b border-spotify-gray">
        {isGraphMode && (
          <label className="flex items-center gap-2 text-sm text-spotify-silver cursor-pointer">
            <input
              type="checkbox"
              checked={useGraph}
              onChange={(e) => setUseGraph(e.target.checked)}
              className="accent-spotify-green"
            />
            <GitBranch size={14} />
            Graph
          </label>
        )}

        <label className="flex items-center gap-2 text-sm text-spotify-silver cursor-pointer">
          <input
            type="checkbox"
            checked={useVector}
            onChange={(e) => setUseVector(e.target.checked)}
            className="accent-spotify-green"
          />
          <Database size={14} />
          Vector
        </label>

        <div className="flex items-center gap-2">
          <label className="text-sm text-spotify-silver">Top K:</label>
          <input
            type="number"
            min={1}
            max={50}
            value={topK}
            onChange={(e) => setTopK(Number(e.target.value))}
            className="spotify-input text-xs py-1 px-2 w-16"
          />
        </div>

        <div className="ml-auto">
          <Button
            size="sm"
            variant="ghost"
            onClick={handleClear}
            disabled={messages.length === 0}
          >
            <Trash2 size={14} /> Clear
          </Button>
        </div>
      </div>

      {/* Messages area */}
      <div
        ref={scrollRef}
        className="flex-1 overflow-y-auto space-y-4 pr-2"
      >
        {messages.length === 0 && (
          <div className="flex flex-col items-center justify-center h-full text-spotify-silver">
            <Database size={40} className="mb-3 opacity-30" />
            <p className="text-sm">Ask a question to test your knowledge base.</p>
            {!isReady && (
              <p className="text-xs text-spotify-lightgray mt-1">
                Store must be in &quot;ready&quot; status to query.
              </p>
            )}
          </div>
        )}

        {messages.map((msg) => (
          <div key={msg.id}>
            {msg.role === 'user' ? (
              <UserBubble content={msg.content} />
            ) : (
              <AssistantBubble message={msg} />
            )}
          </div>
        ))}
      </div>

      {/* Input area */}
      <div className="mt-4 pt-3 border-t border-spotify-gray">
        <div className="flex gap-2 items-end">
          <textarea
            ref={inputRef}
            className="spotify-input flex-1 text-sm resize-none min-h-[42px] max-h-32"
            rows={1}
            placeholder={
              isReady
                ? 'Ask a question about your knowledge base...'
                : 'Store is not ready for queries'
            }
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={handleKeyDown}
            disabled={!isReady || querying}
          />
          <Button
            onClick={handleSend}
            disabled={!input.trim() || querying || !isReady}
            size="md"
          >
            {querying ? (
              <Loader2 size={16} className="animate-spin" />
            ) : (
              <Send size={16} />
            )}
          </Button>
        </div>
      </div>
    </div>
  );
}

function UserBubble({ content }: { content: string }) {
  return (
    <div className="flex justify-end">
      <div className="bg-spotify-green/20 text-spotify-white rounded-2xl rounded-br-sm px-4 py-2.5 max-w-[75%]">
        <p className="text-sm whitespace-pre-wrap">{content}</p>
      </div>
    </div>
  );
}

function AssistantBubble({ message }: { message: ChatMessage }) {
  const [showContext, setShowContext] = useState(false);

  if (message.loading) {
    return (
      <div className="flex justify-start">
        <div className="bg-spotify-gray/30 rounded-2xl rounded-bl-sm px-4 py-3 max-w-[75%]">
          <Loader2 size={16} className="animate-spin text-spotify-silver" />
        </div>
      </div>
    );
  }

  return (
    <div className="flex flex-col items-start max-w-[75%]">
      <div className="bg-spotify-gray/30 rounded-2xl rounded-bl-sm px-4 py-3 w-full">
        <ChatMarkdown content={message.content} variant="default" />
      </div>

      {message.context && (
        <button
          onClick={() => setShowContext((v) => !v)}
          className="flex items-center gap-1 text-xs text-spotify-lightgray hover:text-spotify-silver mt-1.5 ml-2 transition-colors"
        >
          {showContext ? <ChevronUp size={12} /> : <ChevronDown size={12} />}
          Context &amp; Metadata
        </button>
      )}

      {showContext && message.context && (
        <ContextInspector result={message.context} />
      )}
    </div>
  );
}

function ContextInspector({ result }: { result: RAGQueryResult }) {
  const [graphOpen, setGraphOpen] = useState(false);
  const [vectorOpen, setVectorOpen] = useState(false);
  const [metaOpen, setMetaOpen] = useState(true);

  return (
    <div className="mt-2 ml-2 w-full space-y-2">
      {/* Metadata */}
      <CollapsibleSection
        label="Metadata"
        open={metaOpen}
        onToggle={() => setMetaOpen((v) => !v)}
      >
        <pre className="text-[11px] text-spotify-lightgray font-mono whitespace-pre-wrap bg-spotify-black/30 rounded p-2 overflow-x-auto">
          {JSON.stringify(result.metadata, null, 2)}
        </pre>
      </CollapsibleSection>

      {/* Graph context */}
      {result.graph_context.length > 0 && (
        <CollapsibleSection
          label={`Graph Context (${result.graph_context.length})`}
          open={graphOpen}
          onToggle={() => setGraphOpen((v) => !v)}
        >
          <pre className="text-[11px] text-spotify-lightgray font-mono whitespace-pre-wrap bg-spotify-black/30 rounded p-2 overflow-x-auto max-h-60 overflow-y-auto">
            {JSON.stringify(result.graph_context, null, 2)}
          </pre>
        </CollapsibleSection>
      )}

      {/* Vector context */}
      {result.vector_context.length > 0 && (
        <CollapsibleSection
          label={`Vector Context (${result.vector_context.length})`}
          open={vectorOpen}
          onToggle={() => setVectorOpen((v) => !v)}
        >
          <pre className="text-[11px] text-spotify-lightgray font-mono whitespace-pre-wrap bg-spotify-black/30 rounded p-2 overflow-x-auto max-h-60 overflow-y-auto">
            {JSON.stringify(result.vector_context, null, 2)}
          </pre>
        </CollapsibleSection>
      )}
    </div>
  );
}

function CollapsibleSection({
  label,
  open,
  onToggle,
  children,
}: {
  label: string;
  open: boolean;
  onToggle: () => void;
  children: React.ReactNode;
}) {
  return (
    <div className="border border-spotify-gray/50 rounded-lg overflow-hidden">
      <button
        onClick={onToggle}
        className="flex items-center justify-between w-full px-3 py-1.5 text-xs font-medium text-spotify-silver hover:bg-spotify-gray/20 transition-colors"
      >
        {label}
        {open ? <ChevronUp size={12} /> : <ChevronDown size={12} />}
      </button>
      {open && <div className="px-3 pb-2">{children}</div>}
    </div>
  );
}
