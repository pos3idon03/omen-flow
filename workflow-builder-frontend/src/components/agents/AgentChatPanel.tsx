import { useState, useRef, useCallback, useEffect, useId, useLayoutEffect } from 'react';
import { Send, Paperclip, X, Loader2, AlertCircle, MessageSquarePlus, Bot, User, Brain, ChevronDown, ChevronRight } from 'lucide-react';
import Button from '../shared/Button';
import ActionArguments, { VisibleText } from '../shared/ActionArguments';
import ActionReview, { ActionReviewCard } from '../shared/ActionReview';
import KeptText from './KeptText';
import ChatMarkdown from '../shared/ChatMarkdown';
import MessageAttachments from '../shared/MessageAttachments';
import MessageExportMenu from '../shared/MessageExportMenu';
import ConversationExportMenu from '../shared/ConversationExportMenu';
import RunStatus from '../shared/RunStatus';
import WaitingForReviewer from '../shared/WaitingForReviewer';
import { terminateThread, uploadAttachment } from '../../api/execution';
import { streamAgentChat, resumeAgentChat, getChatHistory } from '../../api/agents';
import { waitForReviewer } from '../../api/waitForReviewer';
import { useFocusAfterQuestion } from '../../hooks/useFocusAfterQuestion';
import { useStop } from '../../hooks/useStop';
import {
  afterRefusal, ANSWERED_LONG_AGO, isLastEvent, isQuestionOutdated, keptText, LEFT_QUESTION, questionOf, type Question,
} from '../../utils/runQuestions';
import { plansAfter, runSummary, type AgentPlan } from '../../utils/runProgress';
import { filesAfter } from '../../utils/filesAfter';
import { isAboutTool } from '../../utils/actionReview';
import { isConversationGone, isLost, isNotTaken, isTurnedAway, LOST_REQUEST, NO_LAST_EVENT } from '../../utils/failedRequest';
import type { ApprovalDecision } from '../../types/approval';
import type { AgentChatEvent, AgentChatMessage } from '../../types/agent';
import type { Attachment } from '../../types/execution';
import { firstPress } from '../../utils/firstPress';
import { ACCEPTED_FILES, fileTypeLabel } from '../../utils/attachments';

interface ThinkingEntry {
  kind: 'reasoning';
  content: string;
}

/** What a run has said about itself. */
interface Progress {
  startedAt: number;
  /** What it does now. None from a server that does not say it. */
  status: string;
  /** The plan that was reported last is at the end. */
  plans: AgentPlan[];
  tools: string[];
}

const newRun = (): Progress => ({ startedAt: Date.now(), status: '', plans: [], tools: [] });

interface AgentChatPanelProps {
  agentId: string;
  /** Externally-selected thread; when set, history is loaded from the server. */
  selectedThreadId?: string | null;
  /** Fires when a new thread is created or thread changes during streaming. */
  onThreadChange?: (threadId: string | null) => void;
  /** False while another panel is shown in its place. */
  active?: boolean;
}

function ThinkingBlock({ entries }: { entries: ThinkingEntry[] }) {
  const [expanded, setExpanded] = useState(false);

  if (entries.length === 0) return null;

  return (
    <div className="mb-2">
      <button
        type="button"
        aria-expanded={expanded}
        onClick={() => setExpanded((v) => !v)}
        className="flex items-center gap-1 text-[10px] font-medium text-purple-400 hover:text-purple-300 transition-colors"
      >
        {expanded ? <ChevronDown size={10} /> : <ChevronRight size={10} />}
        <Brain size={10} />
        Agent Reasoning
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

/** The arguments as the event lists them: the server cuts them, so they are shown only without the whole ones. */
function ListedArguments({ args }: { args?: Record<string, string> }) {
  return args ? <ActionArguments args={args} /> : null;
}

export default function AgentChatPanel({
  agentId,
  selectedThreadId,
  onThreadChange,
  active = true,
}: AgentChatPanelProps) {
  const [message, setMessage] = useState('');
  const [attachments, setAttachments] = useState<Attachment[]>([]);
  const [uploading, setUploading] = useState(false);
  const [running, setRunning] = useState(false);
  const [threadId, setThreadId] = useState<string | null>(selectedThreadId ?? null);
  const [messages, setMessages] = useState<AgentChatMessage[]>([]);
  const [streamingResponse, setStreamingResponse] = useState('');
  const [streamingThinking, setStreamingThinking] = useState<ThinkingEntry[]>([]);
  /** The attached files that the server reads now. */
  const [reading, setReading] = useState<AgentChatEvent[]>([]);
  const [progress, setProgress] = useState(newRun);
  /** Also for the events that come before the next drawing. */
  const progressRef = useRef(progress);
  const tell = useCallback((change: Partial<Progress>) => {
    progressRef.current = { ...progressRef.current, ...change };
    setProgress(progressRef.current);
  }, []);
  const [loadingHistory, setLoadingHistory] = useState(false);
  const [isNotLoaded, setNotLoaded] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const loadingId = useId();
  const [error, setError] = useState('');
  const [question, setQuestion] = useState<Question | null>(null);
  const [notice, setNotice] = useState('');
  const abortRef = useRef<AbortController | null>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const scrollRef = useRef<HTMLDivElement>(null);
  const boxRef = useRef<HTMLDivElement>(null);
  const waiting = question?.forReviewer ?? false;
  const deciding = !!question && !waiting;
  const waitingRef = useRef(waiting);
  waitingRef.current = waiting;
  const followRef = useRef<{ runId: string; controller: AbortController; isRunning?: boolean } | null>(null);
  /**
   * The thread whose messages are on the screen. Null in a new chat, undefined when it is neither:
   * a run that was left still writes, or a history was not loaded.
   */
  const shownThreadRef = useRef<string | null | undefined>(null);
  /** The thread of the latest run. Another one can be selected while it works. */
  const runThreadRef = useRef<string | null>(null);

  const { stopping, stop, settle, reset } = useStop({
    isWaiting: () => waitingRef.current,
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
  useFocusAfterQuestion(!!question, running, boxRef);

  const stopFollowing = useCallback(() => {
    followRef.current?.controller.abort();
    // Nothing more is heard of it, so nobody else says that it is over.
    if (followRef.current?.isRunning) setRunning(false);
    followRef.current = null;
  }, []);

  useEffect(() => stopFollowing, [stopFollowing]);

  // Nothing is left to stop once a run has ended.
  useEffect(() => {
    if (!running) settle();
  }, [running, settle]);

  const clearStreaming = useCallback(() => {
    setStreamingResponse('');
    setStreamingThinking([]);
    setReading([]);
  }, []);

  const onThreadChangeRef = useRef(onThreadChange);
  onThreadChangeRef.current = onThreadChange;
  /** The server does not continue this thread. What is on the screen stays, and the next message begins a new one. */
  const leaveThread = useCallback(() => {
    shownThreadRef.current = null;
    runThreadRef.current = null;
    setThreadId(null);
    onThreadChangeRef.current?.(null);
  }, []);

  const clearQuestion = useCallback(() => {
    stopFollowing();
    reset();
    setQuestion(null);
    setNotice('');
  }, [stopFollowing, reset]);

  useEffect(() => {
    if (selectedThreadId === undefined) return;
    setThreadId(selectedThreadId);
    setNotLoaded(false);
    if (!selectedThreadId) {
      // A new chat keeps its first message, and the error of it.
      if (shownThreadRef.current === null) return;
      shownThreadRef.current = running ? undefined : null;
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
    let loading = true;
    setLoadingHistory(true);
    getChatHistory(agentId, selectedThreadId)
      .then((res) => {
        if (loading) setMessages(res.messages);
      })
      .catch((err: Error) => {
        if (!loading) return;
        setMessages([]);
        setError(err.message || 'The conversation could not be loaded.');
        if (isConversationGone(err)) return leaveThread();
        shownThreadRef.current = undefined;
        setNotLoaded(true);
      })
      .finally(() => {
        if (!loading) return;
        loading = false;
        setLoadingHistory(false);
      });
    return () => {
      if (!loading) return;
      loading = false;
      setLoadingHistory(false);
      // It is not on the screen, so it is loaded when it is selected again.
      if (shownThreadRef.current === selectedThreadId) shownThreadRef.current = undefined;
    };
  }, [selectedThreadId, agentId, running, attempt, clearStreaming, clearQuestion, leaveThread]);

  const scrollToBottom = useCallback(() => {
    if (scrollRef.current) {
      scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
    }
  }, []);

  const plan = progress.plans[progress.plans.length - 1];
  const hasPlan = running && !!plan;
  // Before the effects of a card that comes with the same change: it scrolls its own top into view.
  useLayoutEffect(() => {
    scrollToBottom();
  }, [messages, streamingResponse, streamingThinking, hasPlan, scrollToBottom]);

  const handleNewChat = useCallback(() => {
    shownThreadRef.current = running ? undefined : null;
    setThreadId(null);
    setMessages([]);
    clearStreaming();
    clearQuestion();
    setError('');
    setMessage('');
    setAttachments([]);
    onThreadChange?.(null);
  }, [running, onThreadChange, clearStreaming, clearQuestion]);

  const show = useCallback(
    (next: Question) => {
      clearStreaming();
      const { runId } = next;
      const known = !!runId && followRef.current?.runId === runId;
      setQuestion((prev) => (known ? { ...next, state: prev?.state } : next));
      if (!next.forReviewer) return;
      setRunning(false);
      if (!runId || known) return;
      stopFollowing();
      const controller = waitForReviewer(runId, {
        onEvent: (event) => {
          setQuestion(null);
          const isRunning = !isLastEvent(event.type);
          if (!followRef.current?.isRunning) tell(newRun());
          setRunning(isRunning);
          if (followRef.current) followRef.current.isRunning = isRunning;
          handleEventRef.current(event as unknown as AgentChatEvent);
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
        onState: (state) => setQuestion((prev) => prev && { ...prev, state }),
      });
      followRef.current = { runId, controller };
    },
    [clearStreaming, clearQuestion, stopFollowing, tell],
  );

  /** For an 'error' event and for a request that failed. `open` is the question that is certainly still open. */
  const refuse = useCallback(
    (reason: { message?: string }, open: Question | null = null) => {
      const next = afterRefusal(open, reason);
      if (next) show(next);
      setError(isLost(reason) ? LOST_REQUEST : reason.message || 'Agent execution failed');
      if (!isConversationGone(reason)) return;
      setError(`${reason.message} Send your text again to begin a new one.`);
      leaveThread();
    },
    [show, leaveThread],
  );

  const handleEvent = useCallback(
    (event: AgentChatEvent) => {
      // A question can still be ended by a stop that was not answered yet.
      if (event.type === 'interrupt') settle();
      else if (isLastEvent(event.type)) reset();

      setReading((open) => filesAfter(open, event.type, event));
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
        tell({ tools: [...progressRef.current.tools, event.name] });
      } else if (event.type === 'status' && event.label && typeof event.label === 'string') {
        tell({ status: event.label });
      } else if (event.type === 'plan_progress') {
        const agent = typeof event.node === 'string' ? event.node : '';
        tell({ plans: plansAfter(progressRef.current.plans, event.steps, agent) });
      } else if (event.type === 'done') {
        clearStreaming();
        const { plans, tools, startedAt } = progressRef.current;
        if (event.response) {
          setMessages((prev) => [
            ...prev,
            {
              id: `resp-${Date.now()}`,
              role: 'assistant',
              content: event.response!,
              tool_calls: [],
              created_at: new Date().toISOString(),
              run_summary: runSummary(plans, tools.length, Date.now() - startedAt),
            },
          ]);
        }
      } else if (event.type === 'guard_pending' || event.type === 'interrupt') {
        // One question comes as both events, one after the other.
        show(questionOf(event));
      } else if (event.type === 'terminated') {
        clearStreaming();
        setNotice(event.message || 'This was stopped.');
      } else if (event.type === 'error') {
        refuse(event);
      }
    },
    [onThreadChange, clearStreaming, show, refuse, settle, reset, tell],
  );
  const handleEventRef = useRef(handleEvent);
  handleEventRef.current = handleEvent;

  /** Shows what comes of a request. `onFailure` gets an 'error' event, or the error of the request. */
  const listen = useCallback((
    open: (onEvent: (event: AgentChatEvent) => void, onError: (err: Error) => void, onDone: () => void) => AbortController,
    onFailure: (reason: AgentChatEvent | Error) => void,
  ) => {
    let isOver = false;
    let isFree = false;
    const free = () => {
      if (!isFree) setRunning(false);
      isFree = true;
    };
    abortRef.current = open(
      (event) => {
        // The first event of a question says as much as its last one.
        if (isLastEvent(event.type) || event.type === 'guard_pending') isOver = true;
        if (event.type === 'error') {
          onFailure(event);
          free();
        } else handleEvent(event);
      },
      (err) => {
        if (!isOver) onFailure(err);
        free();
      },
      () => {
        if (!isOver) setError(NO_LAST_EVENT);
        free();
      },
    );
  }, [handleEvent]);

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
    if (running || loadingHistory) return;

    const userMsg = message.trim();
    const sentAttachments = [...attachments];
    reset();
    runThreadRef.current = threadId;
    setRunning(true);
    tell(newRun());
    clearStreaming();
    setError('');
    setNotice('');

    const sentId = `temp-${Date.now()}`;
    // The server did not store it: back in the box, to be sent again or not.
    const takeBack = (reason: unknown) => {
      if (!isQuestionOutdated(reason) && !isTurnedAway(reason)) return;
      setMessages((prev) => prev.filter((m) => m.id !== sentId));
      setMessage((prev) => prev || keptText(userMsg, reason));
      setAttachments((prev) => (prev.length > 0 ? prev : sentAttachments));
    };

    setMessages((prev) => [
      ...prev,
      {
        id: sentId,
        role: 'user',
        content: userMsg,
        tool_calls: [],
        attachments: sentAttachments.length > 0 ? sentAttachments : undefined,
        created_at: new Date().toISOString(),
      },
    ]);
    setMessage('');
    setAttachments([]);

    listen(
      (...handlers) => streamAgentChat(agentId, userMsg, threadId, sentAttachments, ...handlers),
      (reason) => {
        takeBack(reason);
        refuse(reason);
      },
    );
  }, [message, attachments, running, loadingHistory, agentId, threadId, listen, refuse, clearStreaming, reset, tell]);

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
    (decision: ApprovalDecision, comment?: string) => {
      if (!threadId || running) return;

      const feedback = decision === 'rejected' ? comment : undefined;
      setQuestion(null);
      reset();
      runThreadRef.current = threadId;
      setRunning(true);
      tell(newRun());
      clearStreaming();
      setError('');
      setNotice('');

      listen(
        (...handlers) => resumeAgentChat(agentId, threadId, decision, feedback, ...handlers, question?.id),
        // Only a refused request has certainly not taken the answer.
        (reason) => refuse(reason, isNotTaken(reason) && !isConversationGone(reason) ? question : null),
      );
    },
    [agentId, threadId, running, question, listen, refuse, clearStreaming, reset, tell],
  );

  const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      handleSend();
    }
  };

  return (
    <div className="flex flex-col h-full bg-spotify-darkgray rounded-lg border border-spotify-gray">
      {active && <KeptText text={message} setText={setMessage} />}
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
        className="flex-1 overflow-y-auto px-4 py-3 space-y-3 min-h-[64px]"
      >
        {loadingHistory && (
          <div role="status" className="flex items-center justify-center gap-2 py-4 text-xs text-spotify-silver">
            <Loader2 size={16} className="animate-spin" aria-hidden />
            <span id={loadingId}>Loading the conversation...</span>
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
                  {msg.run_summary && <p className="mt-1.5 text-xs text-spotify-lightgray">{msg.run_summary}</p>}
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
        {(streamingResponse || streamingThinking.length > 0 || running) && (
          <div className="flex gap-2 justify-start">
            <div className="w-6 h-6 rounded-full bg-spotify-green/20 flex items-center justify-center shrink-0 mt-0.5">
              <Bot size={12} className="text-spotify-green" />
            </div>
            <div className="max-w-[85%] rounded-lg px-3 py-2 text-sm bg-spotify-gray text-spotify-white">
              {streamingThinking.length > 0 && (
                <ThinkingBlock entries={streamingThinking} />
              )}
              {running && !progress.status && progress.tools.length > 0 && (
                <div className="flex flex-wrap gap-1 mb-2">
                  {progress.tools.map((name, i) => (
                    <span
                      key={`${name}-${i}`}
                      className="px-1.5 py-0.5 rounded text-[10px] font-medium bg-purple-500/15 text-purple-400 border border-purple-500/30"
                    >
                      {name}
                    </span>
                  ))}
                </div>
              )}
              {streamingResponse && <ChatMarkdown content={streamingResponse} />}
              {running && (progress.status || plan || reading.length > 0 || !streamingResponse) && (
                <div className={`bg-inherit w-[28rem] max-w-full ${streamingResponse ? 'mt-2' : ''}`}>
                  <RunStatus
                    top="-top-3"
                    label={reading.length > 0
                      ? `Reading ${reading.length > 1 ? `${reading.length} files` : reading[0].filename}...`
                      : progress.status || 'Thinking…'}
                    isHidden={!active}
                    startedAt={progress.startedAt}
                    plan={plan}
                    hasOthers={progress.plans.length > 1}
                  />
                </div>
              )}
            </div>
          </div>
        )}

        {/* Guard approval card */}
        {deciding && !running && (
          <ActionReviewCard
            metadata={isAboutTool(question.metadata) ? question.metadata : { ...question.metadata, action_type: 'guard' }}
            fallback={<ListedArguments args={question.listed} />}
            onAnswer={handleGuardDecision}
          />
        )}

        {waiting && (
          <WaitingForReviewer
            goesOnHere={!!question?.runId}
            state={question?.state}
            stopping={stopping}
            onStop={handleStop}
            onLeave={() => {
              clearQuestion();
              setNotice(question?.state === 'expired' ? ANSWERED_LONG_AGO : LEFT_QUESTION);
            }}
          >
            <ActionReview
              metadata={question?.metadata ?? null}
              fallback={isAboutTool(question?.metadata)
                ? <ListedArguments args={question?.listed} />
                : question?.text && (
                  <p className="text-sm text-spotify-white whitespace-pre-wrap break-words">
                    <VisibleText text={question.text} />
                  </p>
                )}
            />
          </WaitingForReviewer>
        )}

        {notice && <p role="status" className="text-xs text-spotify-silver">{notice}</p>}

        {error && (
          <div role="alert" className="flex items-start gap-2 p-2 rounded-lg bg-red-500/10 border border-red-500/20">
            <AlertCircle size={14} className="text-red-400 shrink-0 mt-0.5" />
            <p className="text-xs text-red-400">{error}</p>
          </div>
        )}
        {error && isNotLoaded && (
          <Button size="sm" variant="secondary" onClick={() => setAttempt((n) => n + 1)}>Try again</Button>
        )}
      </div>

      {/* Attachment chips */}
      {attachments.length > 0 && (
        <div className="flex flex-wrap gap-1.5 px-4 pb-1 overflow-y-auto">
          {attachments.map((att) => (
            <span
              key={att.file_url}
              className="inline-flex items-center gap-1.5 px-2 py-1 rounded-full text-[11px] bg-spotify-gray text-spotify-silver border border-spotify-gray"
            >
              {fileTypeLabel(att)}: {att.original_name}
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
              disabled={running || deciding || loadingHistory}
              aria-describedby={loadingHistory ? loadingId : undefined}
            />
            <input
              ref={fileInputRef}
              type="file"
              accept={ACCEPTED_FILES}
              multiple
              className="hidden"
              onChange={(e) => handleUpload(e.target.files)}
            />
            <button
              type="button"
              onClick={() => fileInputRef.current?.click()}
              disabled={running || uploading || deciding || loadingHistory}
              className="absolute right-2 bottom-2 text-spotify-lightgray hover:text-spotify-white disabled:opacity-40 transition-colors"
              title="Attach file"
            >
              {uploading ? <Loader2 size={16} className="animate-spin" /> : <Paperclip size={16} />}
            </button>
          </div>
          {running ? (
            <Button size="sm" variant="danger" onClick={firstPress(handleStop)} disabled={stopping}>
              {stopping ? 'Stopping...' : 'Stop'}
            </Button>
          ) : (
            <Button
              size="sm"
              onClick={handleSend}
              disabled={deciding || loadingHistory || (!message.trim() && attachments.length === 0)}
              aria-describedby={loadingHistory ? loadingId : undefined}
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
