import { useState, useRef, useCallback, useEffect } from 'react';
import { Send, Paperclip, X, Loader2, AlertCircle, MessageSquarePlus, Bot, User, Brain, ChevronDown, ChevronRight, ShieldAlert, Check, XCircle } from 'lucide-react';
import Button from '../shared/Button';
import ActionArguments, { VisibleText } from '../shared/ActionArguments';
import ChatMarkdown from '../shared/ChatMarkdown';
import MessageAttachments from '../shared/MessageAttachments';
import MessageExportMenu from '../shared/MessageExportMenu';
import ConversationExportMenu from '../shared/ConversationExportMenu';
import WaitingForReviewer from '../shared/WaitingForReviewer';
import { terminateThread, uploadAttachment, type PdfOcrMode } from '../../api/execution';
import { streamAgentChat, resumeAgentChat, getChatHistory } from '../../api/agents';
import { waitForReviewer, type ReviewState } from '../../api/waitForReviewer';
import { useFocusAfterQuestion } from '../../hooks/useFocusAfterQuestion';
import { useStop } from '../../hooks/useStop';
import { isForReviewer, isLastEvent, isNoQuestionLeft, LEFT_QUESTION } from '../../utils/runQuestions';
import type { AgentChatEvent, AgentChatMessage } from '../../types/agent';
import type { Attachment } from '../../types/execution';

interface GuardPendingInfo {
  toolName: string;
  toolDisplayName: string;
  toolArgs: Record<string, string>;
  agentName: string;
  /** Set when the agent asks about a tool that keeps failing, not to use it: its whole question. */
  failure?: string;
}

interface ReviewerWait extends GuardPendingInfo {
  /** False when the rest of the run cannot be shown here. */
  goesOnHere: boolean;
  state?: ReviewState;
}

interface ThinkingEntry {
  kind: 'reasoning';
  content: string;
}

interface AgentChatPanelProps {
  agentId: string;
  /** Matches agent PDF Processing setting; drives which extractor runs at upload. */
  pdfOcrMode?: PdfOcrMode;
  /** Externally-selected thread; when set, history is loaded from the server. */
  selectedThreadId?: string | null;
  /** Fires when a new thread is created or thread changes during streaming. */
  onThreadChange?: (threadId: string | null) => void;
}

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

function fileTypeLabel(mime: string): string {
  if (mime.startsWith('image/')) return 'Image';
  if (mime.includes('pdf')) return 'PDF';
  if (mime.includes('spreadsheet') || mime.includes('excel')) return 'Excel';
  if (mime.includes('presentation') || mime.includes('powerpoint')) return 'PowerPoint';
  if (mime.includes('wordprocessingml') || mime === 'application/msword') return 'Word';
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

function QuestionDetails({ question }: { question: GuardPendingInfo }) {
  const tool = <span className="font-semibold text-spotify-white"><VisibleText text={question.toolDisplayName} /></span>;
  if (question.failure !== undefined) {
    return (
      <>
        <p className="text-sm text-spotify-white">
          The tool {tool} keeps failing. Should the agent try it again, or go on without it?
        </p>
        {question.failure && (
          <p className="max-h-40 overflow-y-auto whitespace-pre-wrap break-words text-xs text-spotify-silver">
            <VisibleText text={question.failure} />
          </p>
        )}
      </>
    );
  }
  return (
    <>
      <p className="text-xs text-spotify-silver">
        The agent wants to execute {tool}.
      </p>
      {Object.keys(question.toolArgs).length > 0 && <ActionArguments args={question.toolArgs} preview />}
    </>
  );
}

export default function AgentChatPanel({
  agentId,
  pdfOcrMode = 'paddleocr',
  selectedThreadId,
  onThreadChange,
}: AgentChatPanelProps) {
  const [message, setMessage] = useState('');
  const [attachments, setAttachments] = useState<Attachment[]>([]);
  const [uploading, setUploading] = useState(false);
  const [running, setRunning] = useState(false);
  const [threadId, setThreadId] = useState<string | null>(selectedThreadId ?? null);
  const [messages, setMessages] = useState<AgentChatMessage[]>([]);
  const [streamingResponse, setStreamingResponse] = useState('');
  const [streamingToolCalls, setStreamingToolCalls] = useState<string[]>([]);
  const [streamingThinking, setStreamingThinking] = useState<ThinkingEntry[]>([]);
  const [loadingHistory, setLoadingHistory] = useState(false);
  const [error, setError] = useState('');
  const [guardPending, setGuardPending] = useState<GuardPendingInfo | null>(null);
  const [rejectFeedback, setRejectFeedback] = useState('');
  const [waiting, setWaiting] = useState<ReviewerWait | null>(null);
  const [notice, setNotice] = useState('');
  const abortRef = useRef<AbortController | null>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const scrollRef = useRef<HTMLDivElement>(null);
  const boxRef = useRef<HTMLDivElement>(null);
  const waitingRef = useRef(waiting);
  waitingRef.current = waiting;
  const followRef = useRef<{ runId: string; controller: AbortController } | null>(null);
  /** The thread whose messages are on the screen. */
  const shownThreadRef = useRef<string | null>(null);
  /** The thread of the latest run. Another one can be selected while it works. */
  const runThreadRef = useRef<string | null>(null);

  const { stopping, stop, settle, reset } = useStop({
    isWaiting: () => !!waitingRef.current,
    onStopped: () => {
      // A run that only waits has no stream of its own to say it.
      clearQuestion();
      setNotice('This was stopped.');
    },
    onLeave: (reason) => {
      clearQuestion();
      setError(reason);
    },
    onMessage: (text, failed) => (failed ? setError(text) : setNotice(text)),
  });
  useFocusAfterQuestion(!!waiting || !!guardPending, running, boxRef);

  const stopFollowing = useCallback(() => {
    followRef.current?.controller.abort();
    followRef.current = null;
  }, []);

  useEffect(() => stopFollowing, [stopFollowing]);

  // Nothing is left to stop once a run has ended.
  useEffect(() => {
    if (!running) settle();
  }, [running, settle]);

  const clearStreaming = useCallback(() => {
    setStreamingResponse('');
    setStreamingToolCalls([]);
    setStreamingThinking([]);
  }, []);

  const clearQuestion = useCallback(() => {
    stopFollowing();
    reset();
    setWaiting(null);
    setGuardPending(null);
    setRejectFeedback('');
    setNotice('');
  }, [stopFollowing, reset]);

  useEffect(() => {
    if (selectedThreadId === undefined) return;
    setThreadId(selectedThreadId);
    if (!selectedThreadId) {
      shownThreadRef.current = null;
      setMessages([]);
      clearStreaming();
      clearQuestion();
      setError('');
      return;
    }
    // The thread of the run that is shown here: it has everything already.
    if (running || selectedThreadId === shownThreadRef.current) return;
    shownThreadRef.current = selectedThreadId;
    clearStreaming();
    clearQuestion();
    setError('');
    let cancelled = false;
    setLoadingHistory(true);
    getChatHistory(agentId, selectedThreadId)
      .then((res) => {
        if (cancelled) return;
        setMessages(res.messages);
      })
      .catch(() => {
        if (!cancelled) setMessages([]);
      })
      .finally(() => {
        if (!cancelled) setLoadingHistory(false);
      });
    return () => { cancelled = true; };
  }, [selectedThreadId, agentId, running, clearStreaming, clearQuestion]);

  const scrollToBottom = useCallback(() => {
    if (scrollRef.current) {
      scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
    }
  }, []);

  useEffect(() => {
    scrollToBottom();
  }, [messages, streamingResponse, streamingThinking, scrollToBottom]);

  const handleNewChat = useCallback(() => {
    shownThreadRef.current = null;
    setThreadId(null);
    setMessages([]);
    clearStreaming();
    clearQuestion();
    setError('');
    setMessage('');
    setAttachments([]);
    onThreadChange?.(null);
  }, [onThreadChange, clearStreaming, clearQuestion]);

  const handleEvent = useCallback(
    (event: AgentChatEvent) => {
      // A question can still be ended by a stop that was not answered yet.
      if (event.type === 'interrupt') settle();
      else if (isLastEvent(event.type)) reset();

      if (event.type === 'thread_id' && event.thread_id) {
        shownThreadRef.current = event.thread_id;
        runThreadRef.current = event.thread_id;
        setThreadId(event.thread_id);
        onThreadChange?.(event.thread_id);
      } else if (event.type === 'thinking' && event.content) {
        setStreamingThinking((prev) => [...prev, { kind: 'reasoning', content: event.content! }]);
      } else if (event.type === 'chunk' && event.content) {
        setStreamingResponse((prev) => prev + event.content);
      } else if (event.type === 'tool_call' && event.name) {
        setStreamingToolCalls((prev) => [...prev, event.name!]);
      } else if (event.type === 'done') {
        clearStreaming();
        if (event.response) {
          setMessages((prev) => [
            ...prev,
            {
              id: `resp-${Date.now()}`,
              role: 'assistant',
              content: event.response!,
              tool_calls: [],
              created_at: new Date().toISOString(),
            },
          ]);
        }
      } else if (event.type === 'guard_pending' || event.type === 'interrupt') {
        // One question comes as both events, one after the other.
        clearStreaming();
        const asked: GuardPendingInfo = {
          toolName: event.tool_name || 'unknown',
          toolDisplayName: event.tool_display_name || event.tool_name || 'unknown',
          toolArgs: event.tool_args || {},
          agentName: event.agent_name || '',
          failure: event.interrupt_type === 'tool_failure' ? event.interrupt_prompt ?? '' : undefined,
        };
        if (!isForReviewer(event.notification_channel)) {
          setGuardPending(asked);
          return;
        }
        const runId = event.resume_run_id;
        const known = !!runId && followRef.current?.runId === runId;
        setWaiting((prev) => ({ ...asked, goesOnHere: !!runId, state: known ? prev?.state : undefined }));
        setRunning(false);
        if (!runId || known) return;
        stopFollowing();
        const controller = waitForReviewer(runId, {
          onEvent: (next) => {
            setWaiting(null);
            setRunning(!isLastEvent(next.type));
            handleEventRef.current(next as unknown as AgentChatEvent);
          },
          onError: (err) => {
            clearQuestion();
            setRunning(false);
            setError(err.message);
          },
          onClosed: (reason) => {
            clearQuestion();
            setNotice(reason);
          },
          onState: (state) => setWaiting((prev) => prev && { ...prev, state }),
        });
        followRef.current = { runId, controller };
      } else if (event.type === 'terminated') {
        clearStreaming();
        setNotice(event.message || 'This was stopped.');
      } else if (event.type === 'error') {
        setError(event.message || 'Agent execution failed');
      }
    },
    [onThreadChange, clearStreaming, clearQuestion, stopFollowing, settle, reset],
  );
  const handleEventRef = useRef(handleEvent);
  handleEventRef.current = handleEvent;

  const handleUpload = useCallback(
    async (files: FileList | null) => {
      if (!files || files.length === 0) return;
      setUploading(true);
      setError('');
      try {
        const results = await Promise.all(
          Array.from(files).map((file) =>
            uploadAttachment(file, { agentId }),
          ),
        );
        setAttachments((prev) => [...prev, ...results.map((r) => r.attachment)]);
      } catch (err) {
        setError(err instanceof Error ? err.message : 'Upload failed');
      } finally {
        setUploading(false);
        if (fileInputRef.current) fileInputRef.current.value = '';
      }
    },
    [agentId],
  );

  const removeAttachment = useCallback((idx: number) => {
    setAttachments((prev) => prev.filter((_, i) => i !== idx));
  }, []);

  const handleSend = useCallback(() => {
    if (!message.trim() && attachments.length === 0) return;
    if (running) return;

    const userMsg = message.trim();
    const sentAttachments = [...attachments];
    reset();
    runThreadRef.current = threadId;
    setRunning(true);
    clearStreaming();
    setError('');
    setNotice('');

    setMessages((prev) => [
      ...prev,
      {
        id: `temp-${Date.now()}`,
        role: 'user',
        content: userMsg,
        tool_calls: [],
        attachments: sentAttachments.length > 0 ? sentAttachments : undefined,
        created_at: new Date().toISOString(),
      },
    ]);
    setMessage('');
    setAttachments([]);

    const controller = streamAgentChat(
      agentId,
      userMsg,
      threadId,
      sentAttachments,
      handleEvent,
      (err) => {
        setError(err.message);
        setRunning(false);
      },
      () => {
        setRunning(false);
      },
    );

    abortRef.current = controller;
  }, [message, attachments, running, agentId, threadId, handleEvent, clearStreaming, reset]);

  const handleStop = () => {
    const runThread = runThreadRef.current;
    if (!runThread) {
      abortRef.current?.abort();
      setRunning(false);
      return;
    }
    setError('');
    void stop(() => terminateThread(runThread));
  };

  const handleGuardDecision = useCallback(
    (decision: 'approved' | 'rejected') => {
      if (!threadId || running) return;

      const feedback = decision === 'rejected' && rejectFeedback.trim() ? rejectFeedback.trim() : undefined;
      const asked = guardPending;
      let accepted = false;
      // The question stays open when the answer was refused, unless it is gone.
      const refuse = (reason: unknown) => {
        if (!accepted && !isNoQuestionLeft(reason)) setGuardPending(asked);
      };
      setGuardPending(null);
      setRejectFeedback('');
      reset();
      runThreadRef.current = threadId;
      setRunning(true);
      clearStreaming();
      setError('');
      setNotice('');

      abortRef.current = resumeAgentChat(
        agentId,
        threadId,
        decision,
        feedback,
        (event: AgentChatEvent) => {
          if (event.type === 'error') refuse(event);
          else accepted = true;
          handleEvent(event);
        },
        (err) => {
          refuse(err);
          setError(err.message);
          setRunning(false);
        },
        () => {
          setRunning(false);
        },
      );
    },
    [agentId, threadId, running, rejectFeedback, guardPending, handleEvent, clearStreaming, reset],
  );

  const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      handleSend();
    }
  };

  return (
    <div className="flex flex-col h-full bg-spotify-darkgray rounded-lg border border-spotify-gray">
      {/* Header */}
      <div className="flex items-center justify-between px-4 py-2 border-b border-spotify-gray shrink-0">
        <div className="flex items-center gap-2">
          <Bot size={14} className="text-spotify-green" />
          <span className="text-xs font-medium text-spotify-white">Agent Chat</span>
          {threadId && (
            <span className="text-[10px] text-spotify-lightgray">
              Thread: {threadId.slice(0, 12)}...
            </span>
          )}
        </div>
        <div className="flex items-center gap-1">
          {messages.length > 0 && (
            <ConversationExportMenu
              messages={messages.map((m) => ({ role: m.role, content: m.content }))}
            />
          )}
          <button
            onClick={handleNewChat}
            className="flex items-center gap-1 px-2 py-1 text-[11px] rounded text-spotify-silver hover:text-spotify-white hover:bg-spotify-gray/50 transition-colors"
            title="Start new chat"
          >
            <MessageSquarePlus size={12} />
            New Chat
          </button>
        </div>
      </div>

      {/* Messages */}
      <div
        ref={scrollRef}
        className="flex-1 overflow-y-auto px-4 py-3 space-y-3 min-h-0"
      >
        {loadingHistory && (
          <div className="flex justify-center py-4">
            <Loader2 size={16} className="animate-spin text-spotify-lightgray" />
          </div>
        )}
        {messages.length === 0 && !running && !error && !loadingHistory && (
          <div className="flex flex-col items-center justify-center h-full text-center py-8">
            <Bot size={28} className="text-spotify-gray mb-2" />
            <p className="text-sm text-spotify-lightgray">
              Send a message to start testing this agent.
            </p>
          </div>
        )}

        {messages.map((msg) => (
          <div
            key={msg.id}
            className={`flex gap-2 ${msg.role === 'user' ? 'justify-end' : 'justify-start'}`}
          >
            {msg.role === 'assistant' && (
              <div className="w-6 h-6 rounded-full bg-spotify-green/20 flex items-center justify-center shrink-0 mt-0.5">
                <Bot size={12} className="text-spotify-green" />
              </div>
            )}
            <div
              className={`max-w-[85%] rounded-lg px-3 py-2 text-sm ${
                msg.role === 'user'
                  ? 'bg-spotify-green/20 text-spotify-white'
                  : 'bg-spotify-gray/50 text-spotify-white'
              }`}
            >
              {msg.role === 'user' && msg.attachments && msg.attachments.length > 0 && (
                <MessageAttachments attachments={msg.attachments} />
              )}
              {msg.role === 'assistant' ? (
                <>
                  <ChatMarkdown content={msg.content} />
                  {msg.content.trim() && (
                    <div className="mt-1.5">
                      <MessageExportMenu markdown={msg.content} />
                    </div>
                  )}
                </>
              ) : (
                <div className="whitespace-pre-wrap break-words">{msg.content}</div>
              )}
            </div>
            {msg.role === 'user' && (
              <div className="w-6 h-6 rounded-full bg-spotify-gray flex items-center justify-center shrink-0 mt-0.5">
                <User size={12} className="text-spotify-silver" />
              </div>
            )}
          </div>
        ))}

        {/* Streaming response */}
        {(streamingResponse || streamingThinking.length > 0 || (running && !streamingResponse)) && (
          <div className="flex gap-2 justify-start">
            <div className="w-6 h-6 rounded-full bg-spotify-green/20 flex items-center justify-center shrink-0 mt-0.5">
              <Bot size={12} className="text-spotify-green" />
            </div>
            <div className="max-w-[85%] rounded-lg px-3 py-2 text-sm bg-spotify-gray/50 text-spotify-white">
              {streamingThinking.length > 0 && (
                <ThinkingBlock entries={streamingThinking} streaming={running} />
              )}
              {streamingToolCalls.length > 0 && (
                <div className="flex flex-wrap gap-1 mb-2">
                  {streamingToolCalls.map((name, i) => (
                    <span
                      key={`${name}-${i}`}
                      className="px-1.5 py-0.5 rounded text-[10px] font-medium bg-purple-500/15 text-purple-400 border border-purple-500/30"
                    >
                      {name}
                    </span>
                  ))}
                </div>
              )}
              {streamingResponse ? (
                <ChatMarkdown content={streamingResponse} />
              ) : (
                <div className="flex items-center gap-2 text-purple-400">
                  <Loader2 size={12} className="animate-spin" />
                  <span className="text-xs">
                    {streamingThinking.length > 0 ? 'Executing...' : 'Reasoning...'}
                  </span>
                </div>
              )}
            </div>
          </div>
        )}

        {/* Guard approval card */}
        {guardPending && !running && (
          <div className="rounded-lg border border-amber-500/30 bg-amber-500/5 p-3 space-y-2">
            <div className="flex items-center gap-2">
              <ShieldAlert size={14} className="text-amber-400 shrink-0" />
              <span className="text-xs font-medium text-amber-300">Tool Approval Required</span>
            </div>
            <QuestionDetails question={guardPending} />
            <div className="space-y-2 pt-1">
              <textarea
                value={rejectFeedback}
                onChange={(e) => setRejectFeedback(e.target.value)}
                placeholder="Optional feedback if rejecting..."
                aria-label="Feedback"
                rows={1}
                className="spotify-input w-full resize-none text-xs"
              />
              <div className="flex gap-2">
                <Button size="sm" onClick={() => handleGuardDecision('approved')}>
                  <Check size={12} />
                  Approve
                </Button>
                <Button size="sm" variant="danger" onClick={() => handleGuardDecision('rejected')}>
                  <XCircle size={12} />
                  Reject
                </Button>
              </div>
            </div>
          </div>
        )}

        {waiting && (
          <WaitingForReviewer
            goesOnHere={waiting.goesOnHere}
            state={waiting.state}
            stopping={stopping}
            onStop={handleStop}
            onLeave={() => {
              clearQuestion();
              setNotice(LEFT_QUESTION);
            }}
          >
            <QuestionDetails question={waiting} />
          </WaitingForReviewer>
        )}

        {notice && <p role="status" className="text-xs text-spotify-silver">{notice}</p>}

        {error && (
          <div role="alert" className="flex items-start gap-2 p-2 rounded-lg bg-red-500/10 border border-red-500/20">
            <AlertCircle size={14} className="text-red-400 shrink-0 mt-0.5" />
            <p className="text-xs text-red-400">{error}</p>
          </div>
        )}
      </div>

      {/* Attachment chips */}
      {attachments.length > 0 && (
        <div className="flex flex-wrap gap-1.5 px-4 pb-1">
          {attachments.map((att) => (
            <span
              key={att.file_url}
              className="inline-flex items-center gap-1.5 px-2 py-1 rounded-full text-[11px] bg-spotify-gray text-spotify-silver border border-spotify-gray"
            >
              {fileTypeLabel(att.mime_type)}: {att.original_name}
              <button type="button" onClick={() => removeAttachment(attachments.indexOf(att))} className="hover:text-spotify-white">
                <X size={10} />
              </button>
            </span>
          ))}
        </div>
      )}

      {/* Input: a reviewer answers, not the person here */}
      {!waiting && (
        <div ref={boxRef} className="flex items-end gap-2 px-4 py-3 border-t border-spotify-gray shrink-0">
          <div className="relative flex-1">
            <textarea
              value={message}
              onChange={(e) => setMessage(e.target.value)}
              onKeyDown={handleKeyDown}
              placeholder="Type a message..."
              aria-label="Message"
              rows={2}
              className="spotify-input w-full resize-none pr-10 text-sm"
              disabled={running || !!guardPending}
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
              disabled={running || uploading || !!guardPending}
              className="absolute right-2 bottom-2 text-spotify-lightgray hover:text-spotify-white disabled:opacity-40 transition-colors"
              title="Attach file"
            >
              {uploading ? <Loader2 size={16} className="animate-spin" /> : <Paperclip size={16} />}
            </button>
          </div>
          {running ? (
            <Button size="sm" variant="danger" onClick={handleStop} disabled={stopping}>
              {stopping ? 'Stopping...' : 'Stop'}
            </Button>
          ) : (
            <Button
              size="sm"
              onClick={handleSend}
              disabled={!!guardPending || (!message.trim() && attachments.length === 0)}
            >
              <Send size={12} />
              Send
            </Button>
          )}
        </div>
      )}
    </div>
  );
}
