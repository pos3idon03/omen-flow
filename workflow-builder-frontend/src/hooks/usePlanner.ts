import { useCallback, useEffect, useRef, useState } from 'react';
import type { RunConnection } from '../components/shared/LostConnection';
import { askForRun } from '../api/askForRun';
import { lookForEnd } from '../api/lookForEnd';
import { followRun, terminateRun } from '../api/runs';
import { sendStop, stopAsked } from '../stores/unsentStops';
import type { PlannerEvent, PlannerLine, PlannerTalk } from '../types/planner';
import { LOST_REQUEST, mayHaveBegun } from '../utils/failedRequest';
import { isLastEvent } from '../utils/runQuestions';
import { tookNothing } from '../utils/tookNothing';
import { useStop } from './useStop';
import { useWaitsForPlace } from './useWaitsForPlace';

/** The request for a run that is on its way. `stop`: the person does not want that run any more. */
interface Asked {
  stop: boolean;
  run?: ReturnType<typeof askForRun>;
}

interface PlannerOptions<Request, Talk extends PlannerTalk, Line extends PlannerLine, Event extends PlannerEvent> {
  conversationId: string | null;
  onConversationCreated?: (id: string) => void;
  initialText?: string;
  start: (request: Request, conversationId: string | null, requestId: string) => Promise<{ run_id: string; conversation_id: string }>;
  read: (id: string) => Promise<Talk>;
  lineOf: (row: Talk['messages'][number]) => Line;
  /** The answer in an event. Null for another result than an answer, undefined when it has none. */
  resultIn: (event: Event) => Line | null | undefined;
  /** A conversation was read, or (null) another one is opened. */
  onOpen?: (talk: Talk | null) => void;
  /** Whether something else than a message shows what came of the last run. */
  isAnswered?: (talk: Talk) => boolean;
  /** Codes of refusals which say that the conversation is not as it is on the screen. */
  outdatedCodes?: string[];
}

const NOT_FOLLOWED = 'This run can no longer be followed here, so its saved messages are shown.';

const textOf = (message: PlannerEvent['message']) => (typeof message === 'object' ? message?.content : message);

/** With this answer at the end, also when it was saved and read already. */
function withAnswer<Line extends PlannerLine>(lines: Line[], answer: Line): Line[] {
  const last = lines[lines.length - 1];
  const isThere = last?.role === 'assistant' && last.content === answer.content;
  return [...(isThere ? lines.slice(0, -1) : lines), answer];
}

/**
 * A chat with a planner: shows what it does on the server, which keeps the conversation. Without this page its run goes
 * on, and it is followed again when the conversation is opened.
 */
export function usePlanner<Request, Talk extends PlannerTalk, Line extends PlannerLine, Event extends PlannerEvent>(
  options: PlannerOptions<Request, Talk, Line, Event>,
) {
  const { conversationId, initialText = '' } = options;
  const [messages, setMessages] = useState<Line[]>([]);
  const [input, setInput] = useState(initialText);
  const [running, setRunning] = useState(false);
  const [isQueued, setQueued] = useState(false);
  const [connection, setConnection] = useState<RunConnection>('open');
  /** What the run has said about its phases. */
  const [progress, setProgress] = useState<Event[]>([]);
  const [loadingHistory, setLoadingHistory] = useState(false);
  const [isNotLoaded, setNotLoaded] = useState(false);
  /** Why the last request gave nothing. */
  const [problem, setProblem] = useState('');
  const [notice, setNotice] = useState('');
  /** Ends the reading for the conversation on the screen: its history, its request and its run. */
  const readingRef = useRef(new AbortController());
  /** The conversation on the screen. Null for a new one, undefined for none yet. */
  const shownRef = useRef<string | null>();
  const runIdRef = useRef<string | null>(null);
  const startRef = useRef<Asked>({ stop: false });
  const optionsRef = useRef(options);
  optionsRef.current = options;

  const { stopping, stop, reset } = useStop({
    isWaiting: () => false,
    onStopped: () => {},
    onLeave: setProblem,
    onMessage: (text, failed) => (failed ? setProblem(text) : setNotice(text)),
  });

  const waitsForPlace = useWaitsForPlace(running && isQueued && connection === 'open');

  const newReading = useCallback(() => {
    readingRef.current.abort();
    readingRef.current = new AbortController();
    return readingRef.current.signal;
  }, []);

  /** `text` is what was sent. It goes back into the box when the server has taken nothing. */
  const fail = useCallback((reason: { message?: PlannerEvent['message']; content?: string }, text = '') => {
    setRunning(false);
    setProblem(mayHaveBegun(reason) ? LOST_REQUEST : reason.content || textOf(reason.message) || 'The planner failed.');
    if (!text || !tookNothing(reason)) return;
    setMessages((prev) => (prev[prev.length - 1]?.role === 'user' ? prev.slice(0, -1) : prev));
    setInput((now) => now || text);
  }, []);

  const loadRef = useRef<(id: string, isUnseen?: boolean) => void>(() => {});

  /** Follows a run from its first event. */
  const follow = useCallback((runId: string, id: string, signal: AbortSignal, text?: string) => {
    runIdRef.current = runId;
    setRunning(true);
    setQueued(true);
    setConnection('open');
    setProgress([]);
    let hasResult = false;
    const end = lookForEnd(runId, () => loadRef.current(id, true), Date.now());
    const onEvent = (event: Event) => {
      end.onEvent(event.type);
      setQueued(false);
      const result = optionsRef.current.resultIn(event);
      if (result !== undefined) hasResult = true;
      if (result) setMessages((prev) => withAnswer(prev, result));
      if (event.type.startsWith('phase_')) setProgress((prev) => [...prev, event]);
      else if (event.type === 'terminated') setNotice(textOf(event.message) || 'This was stopped.');
      else if (event.type === 'error') fail(event, text);
      if (!isLastEvent(event.type)) return;
      reset();
      setRunning(false);
      // It was stopped when its result was saved already.
      if (event.type === 'done' && !hasResult) loadRef.current(id);
    };
    const controller = followRun(runId, (event) => onEvent(event as unknown as Event), fail, undefined, undefined, (next) => {
      setConnection(next);
      end.onConnection(next, signal);
    });
    signal.addEventListener('abort', () => controller.abort());
  }, [fail, reset]);

  /** Reads a conversation, and the run that is at work in it. `isUnseen`: its run ended meanwhile. */
  const load = useCallback((id: string, isUnseen = false) => {
    const signal = newReading();
    setRunning(false);
    setNotLoaded(false);
    setLoadingHistory(true);
    optionsRef.current.read(id).then((talk) => {
      if (signal.aborted) return;
      setLoadingHistory(false);
      // How the last run ended is shown below the messages.
      const rows = [...talk.messages];
      const end = rows[rows.length - 1]?.metadata?.type;
      if (end === 'error') setProblem(rows.pop()!.content);
      if (end === 'stopped') setNotice(rows.pop()!.content);
      setMessages(rows.map(optionsRef.current.lineOf));
      optionsRef.current.onOpen?.(talk);
      const isAnswered = !!end || optionsRef.current.isAnswered?.(talk) || rows[rows.length - 1]?.role === 'assistant';
      if (talk.running_run_id) follow(talk.running_run_id, id, signal);
      else if (isUnseen && !isAnswered) setNotice(NOT_FOLLOWED);
    }, (err: Error) => {
      if (signal.aborted) return;
      setLoadingHistory(false);
      setNotLoaded(true);
      setProblem(err.message || 'The conversation could not be loaded.');
    });
  }, [follow, newReading]);
  loadRef.current = load;

  useEffect(() => {
    // What was begun here is on the screen already.
    if (conversationId === shownRef.current) return;
    shownRef.current = conversationId;
    newReading();
    reset();
    setRunning(false);
    setLoadingHistory(false);
    setNotLoaded(false);
    setMessages([]);
    optionsRef.current.onOpen?.(null);
    setProgress([]);
    setProblem('');
    setNotice('');
    if (conversationId) load(conversationId);
  }, [conversationId, load, newReading, reset]);

  useEffect(() => () => {
    readingRef.current.abort();
    shownRef.current = undefined;
  }, []);

  /** Asks the server for a run, once, and follows it. `text` is what the person wrote for it. */
  const ask = useCallback(async (request: Request, text?: string) => {
    const signal = newReading();
    const starting: Asked = { stop: false };
    const askedIn = shownRef.current ?? null;
    startRef.current = starting;
    runIdRef.current = null;
    reset();
    setRunning(true);
    setQueued(false);
    setConnection('open');
    setProgress([]);
    setProblem('');
    setNotice('');
    try {
      starting.run = askForRun(
        (requestId) => optionsRef.current.start(request, askedIn, requestId),
        // A stop that was pressed is also for a request whose panel is closed.
        () => !signal.aborted || starting.stop,
        () => setConnection('unsent'),
      );
      const run = await starting.run;
      if (!run || signal.aborted) return;
      const id = run.conversation_id!;
      shownRef.current = id;
      if (id !== askedIn) optionsRef.current.onConversationCreated?.(id);
      follow(run.run_id, id, signal, text);
    } catch (err) {
      if (!signal.aborted) {
        reset();
        fail(err as Error, text);
        // For example one from another tab.
        const { code = '' } = err as { code?: string };
        const isOutdated = code === 'thread_busy' || optionsRef.current.outdatedCodes?.includes(code);
        if (askedIn && isOutdated) loadRef.current(askedIn);
      } else if (text && tookNothing(err)) setInput((now) => now || text);
    }
  }, [fail, follow, newReading, reset]);

  /** Sends what the person wrote. False when it cannot be sent now. */
  const say = useCallback((written: string, requestOf: (text: string) => Request): boolean => {
    const text = written.trim();
    if (!text || running || loadingHistory) return false;
    setMessages((prev) => [...prev, { role: 'user', content: text } as Line]);
    setInput('');
    void ask(requestOf(text), text);
    return true;
  }, [ask, loadingHistory, running]);

  const stopRun = () => {
    const runId = runIdRef.current;
    setProblem('');
    if (runId) void stop(() => sendStop(() => terminateRun(runId)));
    else {
      const asked = startRef.current;
      asked.stop = true;
      void stop(() => stopAsked(asked.run, terminateRun));
    }
  };

  const tryAgain = () => {
    setProblem('');
    if (conversationId) load(conversationId);
  };

  return {
    messages, input, setInput, running, waitsForPlace, connection, progress, loadingHistory, isNotLoaded, problem, notice, stopping,
    ask, say, stopRun, tryAgain,
  };
}

/** What the chat needs of it. */
export type PlannerState<Line extends PlannerLine = PlannerLine> = Omit<
  ReturnType<typeof usePlanner<unknown, PlannerTalk, Line, PlannerEvent>>, 'ask' | 'say'
>;

type Needed = 'messages' | 'input' | 'setInput' | 'running' | 'problem' | 'stopRun';
/** The rest is about a stored conversation and its run. A chat without them leaves it out. */
export type PlannerChatState<Line extends PlannerLine = PlannerLine> =
  Pick<PlannerState<Line>, Needed> & Partial<Omit<PlannerState<Line>, Needed>>;
