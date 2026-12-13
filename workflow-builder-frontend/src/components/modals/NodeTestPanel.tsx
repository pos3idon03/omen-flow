import { useState, useRef, useCallback, useEffect } from 'react';
import { Send, Paperclip, X, Loader2, AlertCircle, Brain, ChevronDown, ChevronRight } from 'lucide-react';
import Button from '../shared/Button';
import { useKeptText } from '../../hooks/useKeptText';
import ChatMarkdown from '../shared/ChatMarkdown';
import MessageExportMenu from '../shared/MessageExportMenu';
import { uploadAttachment } from '../../api/execution';
import { streamNodeTest, type NodeTestEvent } from '../../api/nodes';
import { NO_LAST_EVENT } from '../../utils/failedRequest';
import type { Attachment } from '../../types/execution';
import { firstPress } from '../../utils/firstPress';

interface ThinkingEntry {
  kind: 'reasoning';
  content: string;
}

interface NodeTestPanelProps {
  nodeId: string;
  workflowId: string;
  /** @deprecated OCR mode is now resolved server-side from system settings */
  pdfOcrMode?: string;
}

const ACCEPTED_TYPES = [
  'image/jpeg', 'image/png', 'image/gif', 'image/webp',
  'application/pdf',
  'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
  'application/vnd.ms-excel',
  'application/vnd.openxmlformats-officedocument.presentationml.presentation',
  'application/vnd.ms-powerpoint',
];

const ACCEPT_STRING = ACCEPTED_TYPES.join(',');

function fileTypeLabel(mime: string): string {
  if (mime.startsWith('image/')) return 'Image';
  if (mime.includes('pdf')) return 'PDF';
  if (mime.includes('spreadsheet') || mime.includes('excel')) return 'Excel';
  if (mime.includes('presentation') || mime.includes('powerpoint')) return 'PowerPoint';
  return 'File';
}

function ThinkingBlock({ entries, streaming = false }: { entries: ThinkingEntry[]; streaming?: boolean }) {
  const [expanded, setExpanded] = useState(streaming);

  useEffect(() => {
    if (streaming) setExpanded(true);
  }, [streaming]);

  if (entries.length === 0) return null;

  return (
    <div className="mb-2">
      <button
        type="button"
        onClick={() => setExpanded((v) => !v)}
        className="flex items-center gap-1 text-[10px] font-medium text-purple-400 hover:text-purple-300 transition-colors"
      >
        {expanded ? <ChevronDown size={10} /> : <ChevronRight size={10} />}
        <Brain size={10} />
        Agent Reasoning {streaming && <Loader2 size={8} className="animate-spin ml-1" />}
      </button>
      {expanded && (
        <div className="mt-1 pl-2 border-l-2 border-purple-500/40 space-y-1">
          {entries.map((entry, i) => (
            <div key={i}>
              <p className="text-[11px] text-purple-300/80 whitespace-pre-wrap">{entry.content}</p>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

export default function NodeTestPanel({
  nodeId,
  workflowId,
}: NodeTestPanelProps) {
  const [message, setMessage] = useState('');
  useKeptText(message, setMessage);
  const [attachments, setAttachments] = useState<Attachment[]>([]);
  const [uploading, setUploading] = useState(false);
  const [running, setRunning] = useState(false);
  const [response, setResponse] = useState('');
  const [toolCalls, setToolCalls] = useState<string[]>([]);
  const [thinking, setThinking] = useState<ThinkingEntry[]>([]);
  const [error, setError] = useState('');
  const abortRef = useRef<AbortController | null>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const responseRef = useRef<HTMLDivElement>(null);

  const handleUpload = useCallback(
    async (files: FileList | null) => {
      if (!files || files.length === 0) return;
      setUploading(true);
      setError('');
      try {
        const results = await Promise.all(
          Array.from(files).map((file) => uploadAttachment(file)),
        );
        setAttachments((prev) => [...prev, ...results.map((r) => r.attachment)]);
      } catch (err) {
        setError(err instanceof Error ? err.message : 'Upload failed');
      } finally {
        setUploading(false);
        if (fileInputRef.current) fileInputRef.current.value = '';
      }
    },
    [],
  );

  const removeAttachment = useCallback((idx: number) => {
    setAttachments((prev) => prev.filter((_, i) => i !== idx));
  }, []);

  const handleSend = useCallback(() => {
    if (!message.trim() && attachments.length === 0) return;
    if (running) return;

    const sentAttachments = [...attachments];
    setRunning(true);
    setResponse('');
    setToolCalls([]);
    setThinking([]);
    setError('');
    setAttachments([]);

    let isOver = false;
    const controller = streamNodeTest(
      workflowId,
      nodeId,
      message,
      sentAttachments,
      (event: NodeTestEvent) => {
        isOver ||= ['done', 'error', 'terminated'].includes(event.type);
        if (event.type === 'thinking' && event.content) {
          setThinking((prev) => [...prev, { kind: 'reasoning', content: event.content! }]);
          responseRef.current?.scrollTo({ top: responseRef.current.scrollHeight });
        } else if (event.type === 'chunk' && event.content) {
          setResponse((prev) => prev + event.content);
          responseRef.current?.scrollTo({ top: responseRef.current.scrollHeight });
        } else if (event.type === 'tool_call' && event.name) {
          setToolCalls((prev) => [...prev, event.name!]);
        } else if (event.type === 'error') {
          setError(event.message || 'Agent execution failed');
        }
      },
      (err) => {
        if (!isOver) setError(err.message);
        setRunning(false);
      },
      () => {
        if (!isOver) setError(NO_LAST_EVENT);
        setRunning(false);
      },
    );

    abortRef.current = controller;
  }, [message, attachments, running, workflowId, nodeId]);

  const handleStop = useCallback(() => {
    abortRef.current?.abort();
    setRunning(false);
  }, []);

  const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      handleSend();
    }
  };

  return (
    <div className="flex flex-col gap-3 h-full">
      <p className="text-xs text-spotify-lightgray">
        Send a test query to this agent and see its response. The agent runs in isolation with its saved config.
      </p>

      {/* Response area */}
      <div
        ref={responseRef}
        className="flex-1 min-h-[48px] max-h-[240px] overflow-y-auto rounded-lg bg-spotify-gray/50 border border-spotify-gray p-3"
      >
        {!response && !running && !error && (
          <p className="text-sm text-spotify-lightgray italic">Response will appear here...</p>
        )}

        {thinking.length > 0 && (
          <ThinkingBlock entries={thinking} streaming={running} />
        )}


        {response && (
          <>
            <ChatMarkdown content={response} className="max-w-none break-words" />
            {!running && response.trim() && (
              <div className="mt-1.5">
                <MessageExportMenu markdown={response} />
              </div>
            )}
          </>
        )}

        {running && !response && thinking.length === 0 && (
          <div className="flex items-center gap-2 text-sm text-purple-400">
            <Loader2 size={14} className="animate-spin" />
            Reasoning...
          </div>
        )}

        {error && (
          <div className="flex items-start gap-2 p-2 rounded-lg bg-red-500/10 border border-red-500/20">
            <AlertCircle size={14} className="text-red-400 shrink-0 mt-0.5" />
            <p className="text-xs text-red-400">{error}</p>
          </div>
        )}
      </div>

      {/* Attachment chips */}
      {attachments.length > 0 && (
        <div className="flex flex-wrap gap-1.5">
          {attachments.map((att) => (
            <span
              key={att.file_url}
              className="inline-flex items-center gap-1.5 px-2 py-1 rounded-full text-[11px] bg-spotify-gray text-spotify-silver border border-spotify-gray"
            >
              {fileTypeLabel(att.mime_type)}: {att.original_name}
              <button
                type="button"
                onClick={() => removeAttachment(attachments.indexOf(att))}
                className="hover:text-spotify-white"
              >
                <X size={10} />
              </button>
            </span>
          ))}
        </div>
      )}

      {/* Input area */}
      <div className="flex items-end gap-2">
        <div className="relative flex-1">
          <textarea
            value={message}
            onChange={(e) => setMessage(e.target.value)}
            onKeyDown={handleKeyDown}
            placeholder="Type a test message..."
            rows={2}
            className="spotify-input w-full resize-none pr-10 text-sm"
            disabled={running}
          />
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
            disabled={running || uploading}
            className="absolute right-2 bottom-2 text-spotify-lightgray hover:text-spotify-white disabled:opacity-40 transition-colors"
            title="Attach file"
          >
            {uploading ? <Loader2 size={16} className="animate-spin" /> : <Paperclip size={16} />}
          </button>
        </div>
        {running ? (
          <Button size="sm" variant="danger" onClick={firstPress(handleStop)}>
            Stop
          </Button>
        ) : (
          <Button
            size="sm"
            onClick={handleSend}
            disabled={!message.trim() && attachments.length === 0}
          >
            <Send size={12} />
            Send
          </Button>
        )}
      </div>
    </div>
  );
}
