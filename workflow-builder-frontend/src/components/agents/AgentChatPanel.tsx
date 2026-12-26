import { useState, useRef, useCallback, useEffect, useId, useLayoutEffect } from 'react';
import { Send, Paperclip, X, Loader2, AlertCircle, MessageSquarePlus, Bot, User, Brain, ChevronDown, ChevronRight } from 'lucide-react';
import Button from '../shared/Button';
import ActionArguments from '../shared/ActionArguments';
import ActionReview, { ActionReviewCard } from '../shared/ActionReview';
import KeptText from './KeptText';
import ChatMarkdown from '../shared/ChatMarkdown';
import MessageAttachments, { FileDownloads } from '../shared/MessageAttachments';
import MessageExportMenu from '../shared/MessageExportMenu';
import ConversationExportMenu from '../shared/ConversationExportMenu';
import LostConnection, { type RunConnection } from '../shared/LostConnection';
import RunStatus from '../shared/RunStatus';
import RequestText from '../shared/RequestText';
import WaitingForReviewer from '../shared/WaitingForReviewer';
import { terminateThread, uploadAttachment } from '../../api/execution';
import { startAgentRun, resumeAgentRun, getChatHistory } from '../../api/agents';
import { askForRun } from '../../api/askForRun';
import { lookForEnd } from '../../api/lookForEnd';
import { followRun, terminateRun, type StartRunResponse } from '../../api/runs';
import { waitForReviewer } from '../../api/waitForReviewer';
import { useFocusAfterQuestion } from '../../hooks/useFocusAfterQuestion';
import { useStop } from '../../hooks/useStop';
import { sendStop, stopAsked } from '../../stores/unsentStops';
import { useWaitsForPlace, WAITS_FOR_PLACE } from '../../hooks/useWaitsForPlace';
import {
  afterRefusal, CLOSED_LONG_AGO, isLastEvent, keptText, LEFT_QUESTION, questionOf, type Question,
} from '../../utils/runQuestions';
import { plansAfter, type AgentPlan } from '../../utils/runProgress';
import { filesAfter } from '../../utils/filesAfter';
import { isAboutTool } from '../../utils/actionReview';
import { isConversationGone, LOST_REQUEST, mayHaveBegun } from '../../utils/failedRequest';
import { tookNothing } from '../../utils/tookNothing';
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

/** As the server names them. */
const DRAFT_THREAD = /^ag-.{8}-draft-/;

const NOT_FOLLOWED =
  'This run can no longer be followed here, so its saved messages are shown.';

const newRun = (startedAt = Date.now()): Progress => ({ startedAt, status: '', plans: [], tools: [] });

/** With this answer at the end, also when it has been saved and read already. */
function withAnswer(messages: AgentChatMessage[], answer?: AgentChatMessage): AgentChatMessage[] {
  if (answer?.role !== 'assistant') return messages;
  const last = messages[messages.length - 1];
  const isThere = last?.role === 'assistant' && last.content === answer.content;
  if (!isThere) return [...messages, answer];
  const attachments = last.attachments?.length ? last.attachments : answer.attachments;
  return [...messages.slice(0, -1), { ...last, attachments, run_summary: answer.run_summary }];
}

/** What the server saves above the files of a run that has no answer. */
const FILES_MADE = 'These files were made before the work ended:';

const isFromPerson = (m: AgentChatMessage) => m.role === 'user';
/** What was said since the last message of the person. */
const lastTurn = (messages: AgentChatMessage[]) => messages.slice(messages.map(isFromPerson).lastIndexOf(true) + 1);

/** With the files of a run that ended without an answer, but for those that its turn shows already. */
function withFiles(messages: AgentChatMessage[], files?: Attachment[] | null): AgentChatMessage[] {
  const there = new Set(lastTurn(messages).flatMap((m) => m.attachments ?? []).map((file) => file.storage_path));
  const attachments = (files ?? []).filter((file) => !file.storage_path || !there.has(file.storage_path));
  if (attachments.length === 0) return messages;
  return [...messages, {
    id: `files-${Date.now()}`, role: 'assistant', content: FILES_MADE, tool_calls: [], attachments, created_at: new Date().toISOString(),
  }];
}

/** Whether the saved messages have all of those on the screen, and what came of the last one. */
const hasEnd = (saved: AgentChatMessage[], shown: AgentChatMessage[]) =>
  lastTurn(saved).length > 0 && saved.filter(isFromPerson).length >= shown.filter(isFromPerson).length;

/** What comes before the message of a run is saved. */
const BEFORE_IT_BEGINS = new Set(['thread_id', 'doc_progress', 'doc_done']);

/** With the size that a finger needs where there is one. */
const ICON_BUTTON = 'inline-flex shrink-0 items-center justify-center transition-colors [@media(pointer:coarse)]:h-11 [@media(pointer:coarse)]:w-11';

const isThreadBusy = (reason: unknown) => (reason as { code?: string }).code === 'thread_busy';

/** The request for a run that is on its way. `stop`: the person does not want that run any more. */
interface Asked {
  stop: boolean;
  run?: ReturnType<typeof askForRun>;
}

interface AgentChatPanelProps {
  agentId: string;
  /** Externally-selected thread; when set, history is loaded from the server. */
  selectedThreadId?: string | null;
  /** Fires when a new thread is created, or the one on the screen cannot go on. */
  onThreadChange?: (threadId: string | null) => void;
  /** Fires when a run begins or ends here, so that the list of threads can say it. */
  onRunChange?: () => void;
  /** False while another panel is shown in its place. */
  active?: boolean;
  /** The agent has a draft: a new thread tests it. */
  withDraft?: boolean;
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
        className="flex items-center gap-1 text-xs font-medium text-accent-ink hover:text-accent-ink transition-colors"
      >
        {expanded ? <ChevronDown size={10} /> : <ChevronRight size={10} />}
        <Brain size={10} />
        Agent Reasoning
      </button>
      {expanded && (
        <div className="mt-1 pl-2 border-l-2 border-accent/40 space-y-1">
          {entries.map((entry, i) => (
            <div key={i}>
              <p className="text-xs text-accent-ink whitespace-pre-wrap">{entry.content}</p>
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
  onRunChange,
  active = true,
  withDraft = false,
}: AgentChatPanelProps) {
  const [message, setMessage] = useState('');
  const [attachments, setAttachments] = useState<Attachment[]>([]);
  const [uploading, setUploading] = useState(false);
  const [running, setRunning] = useState(false);
  const [threadId, setThreadId] = useState<string | null>(selectedThreadId ?? null);
  const [messages, setMessages] = useState<AgentChatMessage[]>([]);
  const messagesRef = useRef(messages);
  messagesRef.current = messages;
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
  /** Of the run that is shown as at work. Nobody reads here what comes of a run once the panel is gone. */
  const [connection, setConnection] = useState<RunConnection>('open');
  /** The run has an id and has not said anything yet. */
  const [isQueued, setQueued] = useState(false);
  const waitsForPlace = useWaitsForPlace(running && isQueued && connection === 'open');
  const abortRef = useRef<AbortController | null>(null);
  /** Ends the reading of a history that is still loading. */
  const cancelLoadRef = useRef(() => {});
  useEffect(() => () => {
    abortRef.current?.abort();
    cancelLoadRef.current();
  }, []);
  const runIdRef = useRef<string | null>(null);
  const startRef = useRef<Asked>({ stop: false });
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
   * a run was asked for and left before it had an id, or a history was not loaded.
   */
  const shownThreadRef = useRef<string | null | undefined>(null);
  const runThreadRef = useRef<string | null>(null);
  /** The thread that is selected. */
  const threadIdRef = useRef(threadId);
  threadIdRef.current = threadId;
  /** The thread of a run whose end nobody has seen. */
  const unseenThreadRef = useRef<string | null>(null);
  /** The run whose question was answered, and whose events were gone, when the history was read again for it. */
  const expiredRunRef = useRef<string | null>(null);
  const showSavedRef = useRef(() => {});
  const showEndRef = useRef(() => {});
  const showRef = useRef<(next: Question) => void>(() => {});
  const followOpenedRef = useRef<(runId: string, saved: AgentChatMessage[], thread: string) => void>(() => {});

  const { stopping, stop, settle, reset } = useStop({
    isWaiting: () => waitingRef.current,
    onStopped: () => {
      // A run that only waits has no stream of its own to say it.
      clearQuestion();
      setNotice('This was stopped.');
      showEndRef.current();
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

  const onRunChangeRef = useRef(onRunChange);
  onRunChangeRef.current = onRunChange;
  // Nothing is left to stop once a run has ended.
  const wasRunningRef = useRef(false);
  useEffect(() => {
    if (!running) settle();
    if (!running && wasRunningRef.current) onRunChangeRef.current?.();
    wasRunningRef.current = running;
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

  /** Reads a thread: its messages, and the run that is at work on it or the question that it waits with. */
  const load = useCallback((thread: string, isReread = false) => {
    cancelLoadRef.current();
    let isLoading = true;
    /** Returns whether it was still wanted. */
    const end = () => {
      if (!isLoading) return false;
      isLoading = false;
      setLoadingHistory(false);
      return true;
    };
    const cancel = () => {
      // It is not on the screen, so it is loaded when it is selected again.
      if (end() && shownThreadRef.current === thread) shownThreadRef.current = undefined;
    };
    cancelLoadRef.current = cancel;
    setLoadingHistory(true);
    getChatHistory(agentId, thread).then(
      ({ messages: saved, running_run_id, open_question }) => {
        if (!end()) return;
        clearQuestion();
        setMessages(saved);
        runThreadRef.current = thread;
        const isUnseen = unseenThreadRef.current === thread;
        unseenThreadRef.current = null;
        if (running_run_id) followOpenedRef.current(running_run_id, saved, thread);
        else if (open_question) showRef.current(questionOf(open_question));
        else if (isUnseen) setNotice(NOT_FOLLOWED);
      },
      (err: Error) => {
        if (!end() || isReread) return;
        setMessages([]);
        setError(err.message || 'The conversation could not be loaded.');
        if (isConversationGone(err)) return leaveThread();
        shownThreadRef.current = undefined;
        setNotLoaded(true);
      },
    );
    return cancel;
  }, [agentId, clearQuestion, leaveThread]);

  /** Stops to read the run on the screen. The run goes on, and is followed again when its thread is opened. */
  const leaveRun = useCallback(() => {
    abortRef.current?.abort();
    stopFollowing();
    setRunning(false);
  }, [stopFollowing]);

  useEffect(() => {
    if (selectedThreadId === undefined) return;
    setThreadId(selectedThreadId);
    setNotLoaded(false);
    // A new chat keeps its first message, and the error of it. The thread on the screen has everything already.
    if (selectedThreadId === shownThreadRef.current) return;
    if (running) {
      // Without an id it can still be refused: then its text goes back into the box first.
      if (runIdRef.current) return leaveRun();
      if (selectedThreadId) return;
    }
    cancelLoadRef.current();
    clearStreaming();
    clearQuestion();
    setError('');
    if (!selectedThreadId) {
      shownThreadRef.current = running ? undefined : null;
      setMessages([]);
      return;
    }
    shownThreadRef.current = selectedThreadId;
    return load(selectedThreadId);
  }, [selectedThreadId, running, attempt, clearStreaming, clearQuestion, load, leaveRun]);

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
    const isAsking = running && !runIdRef.current;
    if (running && !isAsking) leaveRun();
    cancelLoadRef.current();
    shownThreadRef.current = isAsking ? undefined : null;
    setThreadId(null);
    setMessages([]);
    clearStreaming();
    clearQuestion();
    setError('');
    setMessage('');
    setAttachments([]);
    onThreadChange?.(null);
  }, [running, onThreadChange, clearStreaming, clearQuestion, leaveRun]);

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
      const end = lookForEnd(runId, () => showSavedRef.current());
      const controller = waitForReviewer(runId, {
        onEvent: (event) => {
          end.onEvent(event.type);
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
        onState: (state) => {
          // Once: its answer can still wait in the queue, and then the history has the same question.
          if (state === 'expired' && expiredRunRef.current !== runId) {
            expiredRunRef.current = runId;
            showSavedRef.current();
          } else setQuestion((prev) => prev && { ...prev, state });
        },
        onConnection: (next) => {
          setConnection(next);
          end.onConnection(next, controller.signal);
        },
      });
      followRef.current = { runId, controller };
    },
    [clearStreaming, clearQuestion, stopFollowing, tell],
  );

  showRef.current = show;

  /** For an 'error' event and for a request that failed. `open` is the question that is certainly still open. */
  const refuse = useCallback(
    (reason: { message?: string; attachments?: Attachment[] | null }, open: Question | null = null) => {
      const next = afterRefusal(open, reason);
      if (next) show(next);
      setMessages((prev) => withFiles(prev, reason.attachments));
      setError(mayHaveBegun(reason) ? LOST_REQUEST : reason.message || 'Agent execution failed');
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
      if (event.type === 'thinking' && event.content) {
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
        if (event.response || event.attachments?.length) {
          const answer: AgentChatMessage = {
            id: `resp-${Date.now()}`,
            role: 'assistant',
            content: event.response ?? '',
            tool_calls: [],
            attachments: event.attachments,
            created_at: new Date().toISOString(),
            run_summary: event.run_summary,
          };
          setMessages((prev) => withAnswer(prev, answer));
        }
      } else if (event.type === 'guard_pending' || event.type === 'interrupt') {
        // One question comes as both events, one after the other.
        show(questionOf(event));
      } else if (event.type === 'terminated') {
        clearStreaming();
        setMessages((prev) => withFiles(prev, event.attachments));
        setNotice(event.message || 'This was stopped.');
      } else if (event.type === 'error') {
        refuse(event);
      }
    },
    [clearStreaming, show, refuse, settle, reset, tell],
  );
  const handleEventRef = useRef(handleEvent);
  handleEventRef.current = handleEvent;

  /** The run cannot be followed to its end any more: shows what is saved of its conversation, as after a reload. */
  const showSaved = useCallback(() => {
    abortRef.current?.abort();
    clearStreaming();
    clearQuestion();
    setRunning(false);
    shownThreadRef.current = undefined;
    unseenThreadRef.current = runThreadRef.current;
    setAttempt((n) => n + 1);
  }, [clearStreaming, clearQuestion]);
  showSavedRef.current = showSaved;

  /** After a question was stopped: no event tells what was made before it, but it is saved. */
  showEndRef.current = () => {
    const thread = runThreadRef.current;
    const latest = abortRef.current;
    if (!thread) return;
    getChatHistory(agentId, thread).then(({ messages: saved }) => {
      const isHere = shownThreadRef.current === thread && abortRef.current === latest && !latest?.signal.aborted;
      if (isHere && hasEnd(saved, messagesRef.current)) setMessages(saved);
    }).catch(() => {}); // What is on the screen stays.
  };

  /**
   * Follows a run from its first event. `reading` ends only the reading, not the run. `opened` are the saved messages
   * of its thread when it was not asked for here: what it has said or saved since comes from the server.
   */
  const follow = useCallback((
    runId: string, thread: string, reading: AbortController, onFailure: (reason: AgentChatEvent) => void, opened?: AgentChatMessage[],
  ) => {
    const { signal } = reading;
    let hasBegun = false;
    let isOver = false;
    /** Why it ended without an answer. */
    let how = '';
    const reread = (isLast: boolean, hasAnswered = false) => getChatHistory(agentId, thread).then(({ messages: saved }) => {
      if (signal.aborted || abortRef.current !== reading || isOver !== isLast) return;
      if (!opened && !hasEnd(saved, messagesRef.current)) return;
      // It can be in more than one message: what an action has done is saved apart from how the run ended.
      const isSaid = (text: string) => !lastTurn(saved).reduce((left, m) => left.replace(m.content, ''), text).trim();
      setMessages((prev) => (hasAnswered ? withAnswer(saved, prev[prev.length - 1]) : saved));
      // The conversation says it now, and after a reload too.
      setError((prev) => (isSaid(prev) ? '' : prev));
      setNotice((prev) => (isSaid(prev) ? '' : prev));
    }).catch(() => {}); // What is on the screen stays.

    runIdRef.current = runId;
    setQueued(true);
    const end = lookForEnd(runId, () => showSavedRef.current(), Date.now());
    const controller = followRun(
      runId,
      (event) => {
        end.onEvent(event.type);
        setQueued(false);
        if (event.type === 'error') onFailure(event as unknown as AgentChatEvent);
        else handleEventRef.current(event as unknown as AgentChatEvent);
        if (!hasBegun && !BEFORE_IT_BEGINS.has(event.type)) {
          hasBegun = true;
          onRunChangeRef.current?.();
          // It waited in the queue when its thread was opened, so its message was not saved yet.
          if (opened && opened[opened.length - 1]?.role !== 'user') void reread(false);
        }
        if (!isLastEvent(event.type)) return;
        isOver = true;
        setRunning(false);
        if ((event.type === 'error' && !event.refused) || event.type === 'terminated') how = String(event.message ?? '');
        if (opened || how) void reread(true, event.type === 'done');
      },
      (err) => {
        setError(err.message);
        setRunning(false);
      },
      undefined,
      undefined,
      (next) => {
        setConnection(next);
        end.onConnection(next, signal);
      },
    );
    signal.addEventListener('abort', () => controller.abort());
  }, [agentId]);

  followOpenedRef.current = (runId, saved, thread) => {
    const last = saved[saved.length - 1];
    const asked = last?.role === 'user' ? Date.parse(last.created_at ?? '') : NaN;
    abortRef.current = new AbortController();
    clearStreaming();
    setConnection('open');
    // The clock of the server can be ahead.
    tell(newRun(Math.min(asked || Date.now(), Date.now())));
    setRunning(true);
    follow(runId, thread, abortRef.current, refuse, saved);
  };

  /** Asks the server for a run, once, and follows it. `onFailure` gets an 'error' event, or the error of the request. */
  const begin = useCallback(async (
    request: (requestId: string) => Promise<StartRunResponse>, onFailure: (reason: AgentChatEvent | Error) => void,
  ) => {
    const reading = new AbortController();
    const { signal } = reading;
    const starting: Asked = { stop: false };
    const askedIn = threadIdRef.current;
    /** Another conversation can have been opened meanwhile: that one stays. */
    const isHere = () => !signal.aborted && shownThreadRef.current !== undefined && threadIdRef.current === askedIn;
    abortRef.current = reading;
    startRef.current = starting;
    runIdRef.current = null;
    setQueued(false);
    setConnection('open');
    // A history that was not loaded is not waited for: what is on the screen from here on is this conversation.
    if (shownThreadRef.current === undefined) shownThreadRef.current = askedIn;

    let run: Awaited<ReturnType<typeof askForRun>>;
    try {
      // A stop that was pressed is also for a request whose panel is closed.
      starting.run = askForRun(request, () => !signal.aborted || starting.stop, () => setConnection('unsent'));
      run = await starting.run;
    } catch (err) {
      if (signal.aborted) return;
      onFailure(err as Error);
      setRunning(false);
      // The run that is at work there is not known here, for example one from another tab.
      if (isThreadBusy(err) && askedIn && isHere()) load(askedIn, true);
      return;
    }
    if (!run) return;
    const { run_id: runId, thread_id: runThread } = run;
    if (!isHere()) {
      if (!signal.aborted) setRunning(false);
      return;
    }
    runThreadRef.current = runThread;
    shownThreadRef.current = runThread;
    threadIdRef.current = runThread;
    setThreadId(runThread);
    onThreadChangeRef.current?.(runThread);
    follow(runId, runThread, reading, onFailure);
  }, [follow, load]);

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

    stopFollowing();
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
      if (!tookNothing(reason)) return;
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

    void begin(
      (requestId) => startAgentRun(agentId, userMsg, threadId, sentAttachments, requestId, ...(withDraft ? [true] : [])),
      (reason) => {
        takeBack(reason);
        refuse(reason);
      },
    );
  }, [message, attachments, running, loadingHistory, agentId, threadId, withDraft, begin, refuse, clearStreaming, stopFollowing, reset, tell]);

  const handleStop = () => {
    const runThread = runThreadRef.current;
    const runId = followRef.current?.runId ?? (running ? runIdRef.current : null);
    setError('');
    if (runId) void stop(() => sendStop(() => terminateRun(runId)));
    else if (running) {
      const asked = startRef.current;
      asked.stop = true;
      void stop(() => stopAsked(asked.run, terminateRun));
    // After a refusal only the conversation is known, not the run that waits.
    } else if (runThread) void stop(() => terminateThread(runThread));
  };

  const handleGuardDecision = useCallback(
    (decision: ApprovalDecision, comment?: string) => {
      if (!threadId || running) return;

      const feedback = decision === 'rejected' ? comment : undefined;
      stopFollowing();
      setQuestion(null);
      reset();
      runThreadRef.current = threadId;
      setRunning(true);
      tell(newRun());
      clearStreaming();
      setError('');
      setNotice('');

      void begin(
        (requestId) => resumeAgentRun(agentId, threadId, decision, feedback, question?.id, requestId),
        // Only a refused request has certainly not taken the answer.
        (reason) => refuse(reason, tookNothing(reason) && !isConversationGone(reason) ? question : null),
      );
    },
    [agentId, threadId, running, question, begin, refuse, clearStreaming, stopFollowing, reset, tell],
  );

  const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      handleSend();
    }
  };

  return (
    <div className="flex flex-col h-full bg-surface rounded-lg border border-line">
      {active && <KeptText text={message} setText={setMessage} />}
      {/* Header */}
      <div className="flex items-center justify-between px-4 py-2 border-b border-line shrink-0">
        <div className="flex items-center gap-2">
          <Bot size={14} className="text-accent-ink" />
          <span className="text-xs font-medium text-ink">Agent Chat</span>
          {threadId && (
            <span className="text-xs text-ink-subtle">
              Thread: {threadId.slice(0, 12)}...
            </span>
          )}
          {withDraft && (
            <span className="text-xs text-warning">
              {!threadId || DRAFT_THREAD.test(threadId) ? 'Tests the draft' : 'With the published agent. A new chat tests the draft.'}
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
            className="flex items-center gap-1 px-2 py-1 text-xs rounded-md text-ink-muted hover:text-ink hover:bg-surface-sunken transition-colors"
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
          <div role="status" className="flex items-center justify-center gap-2 py-4 text-xs text-ink-muted">
            <Loader2 size={16} className="animate-spin" aria-hidden />
            <span id={loadingId}>Loading the conversation...</span>
          </div>
        )}
        {messages.length === 0 && !running && !error && !loadingHistory && (
          <div className="flex flex-col items-center justify-center h-full text-center py-8">
            <Bot size={28} className="text-line-strong mb-2" />
            <p className="text-sm text-ink-subtle">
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
              <div className="w-6 h-6 rounded-full bg-accent-soft flex items-center justify-center shrink-0 mt-0.5">
                <Bot size={12} className="text-accent-ink" />
              </div>
            )}
            <div
              className={`max-w-[85%] rounded-lg px-3 py-2 text-sm ${
                msg.role === 'user'
                  ? 'bg-accent-soft text-ink'
                  : 'bg-surface-sunken text-ink'
              }`}
            >
              {msg.role === 'user' && msg.attachments && msg.attachments.length > 0 && (
                <MessageAttachments attachments={msg.attachments} />
              )}
              {msg.role === 'assistant' ? (
                <>
                  <ChatMarkdown content={msg.content} />
                  {!!msg.attachments?.length && <FileDownloads files={msg.attachments} />}
                  {msg.run_summary && <p className="mt-1.5 text-xs text-ink-subtle">{msg.run_summary}</p>}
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
              <div className="w-6 h-6 rounded-full bg-surface-sunken flex items-center justify-center shrink-0 mt-0.5">
                <User size={12} className="text-ink-muted" />
              </div>
            )}
          </div>
        ))}

        {/* Streaming response */}
        {(streamingResponse || streamingThinking.length > 0 || running) && (
          <div className="flex gap-2 justify-start">
            <div className="w-6 h-6 rounded-full bg-accent-soft flex items-center justify-center shrink-0 mt-0.5">
              <Bot size={12} className="text-accent-ink" />
            </div>
            <div className="max-w-[85%] rounded-lg px-3 py-2 text-sm bg-surface-sunken text-ink">
              {streamingThinking.length > 0 && (
                <ThinkingBlock entries={streamingThinking} />
              )}
              {running && !progress.status && progress.tools.length > 0 && (
                <div className="flex flex-wrap gap-1 mb-2">
                  {progress.tools.map((name, i) => (
                    <span
                      key={`${name}-${i}`}
                      className="px-1.5 py-0.5 rounded text-xs font-medium bg-accent-soft text-accent-ink border border-accent/40"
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
                      : progress.status || (waitsForPlace ? WAITS_FOR_PLACE : 'Thinking…')}
                    isHidden={!active}
                    startedAt={progress.startedAt}
                    plan={plan}
                    hasOthers={progress.plans.length > 1}
                  />
                </div>
              )}
              {running && (
                <LostConnection connection={connection} goesOn="The agent keeps working on the server." isHidden={!active} />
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
              setNotice(question?.state === 'expired' ? CLOSED_LONG_AGO : LEFT_QUESTION);
            }}
          >
            <ActionReview
              metadata={question?.metadata ?? null}
              fallback={isAboutTool(question?.metadata)
                ? <ListedArguments args={question?.listed} />
                : <RequestText text={question?.text ?? ''} metadata={question?.metadata} />}
            />
          </WaitingForReviewer>
        )}

        {notice && <p role="status" className="text-xs text-ink-muted">{notice}</p>}

        {error && (
          <div role="alert" className="flex items-start gap-2 p-2 rounded-lg bg-danger-soft border border-danger/40">
            <AlertCircle size={14} className="text-danger shrink-0 mt-0.5" />
            <p className="text-xs text-danger">{error}</p>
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
              className="inline-flex items-center gap-1 pl-2 pr-0.5 py-0.5 rounded-full text-xs bg-surface-sunken text-ink-muted border border-line"
            >
              {fileTypeLabel(att)}: {att.original_name}
              <button
                type="button"
                aria-label={`Remove ${att.original_name}`}
                onClick={() => removeAttachment(attachments.indexOf(att))}
                className={`${ICON_BUTTON} h-6 w-6 rounded-full hover:text-ink`}
              >
                <X size={12} aria-hidden />
              </button>
            </span>
          ))}
        </div>
      )}

      {/* Input: a reviewer answers, not the person here */}
      {!waiting && (
        <div ref={boxRef} className="flex items-end gap-2 px-4 py-3 border-t border-line shrink-0">
          <div className="relative flex-1">
            <textarea
              value={message}
              onChange={(e) => setMessage(e.target.value)}
              onKeyDown={handleKeyDown}
              placeholder="Type a message..."
              aria-label="Message"
              rows={2}
              className="field w-full resize-none pr-10 [@media(pointer:coarse)]:pr-12 text-sm"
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
              className={`${ICON_BUTTON} absolute right-1 bottom-1 h-8 w-8 rounded-md text-ink-subtle hover:text-ink disabled:opacity-40`}
              aria-label={uploading ? 'Attaching files' : 'Attach files'}
              title="Attach files"
            >
              {uploading
                ? <Loader2 size={16} aria-hidden className="animate-spin motion-reduce:animate-none" />
                : <Paperclip size={16} aria-hidden />}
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
