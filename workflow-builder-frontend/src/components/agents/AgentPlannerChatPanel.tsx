import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { Bot, ClipboardCheck, Loader2, Send, User, Wrench } from 'lucide-react';
import Button from '../shared/Button';
import KeptText from './KeptText';
import ChatMarkdown from '../shared/ChatMarkdown';
import MessageExportMenu from '../shared/MessageExportMenu';
import ConversationExportMenu from '../shared/ConversationExportMenu';
import LostConnection, { type RunConnection } from '../shared/LostConnection';
import { getPlannerConversation, startAgentPlanner } from '../../api/agents';
import { askForRun } from '../../api/askForRun';
import { lookForEnd } from '../../api/lookForEnd';
import { followRun, terminateRun } from '../../api/runs';
import { useStop } from '../../hooks/useStop';
import { sendStop, stopAsked } from '../../stores/unsentStops';
import { useWaitsForPlace, WAITS_FOR_PLACE } from '../../hooks/useWaitsForPlace';
import { parsePlannedPrompt, type PlannedPrompt } from '../../utils/parsePlannedPrompt';
import { isLastEvent } from '../../utils/runQuestions';
import { LOST_REQUEST, mayHaveBegun } from '../../utils/failedRequest';
import { tookNothing } from '../../utils/tookNothing';
import type {
  AgentPlannerRequest,
  AgentPlannerStreamEvent,
  PlannerAnalysis,
  PlannerConversation,
  PlannerRecommendedTool,
  PlannerToolSelection,
} from '../../types/agent';
import { firstPress } from '../../utils/firstPress';

/** The request for a run that is on its way. `stop`: the person does not want that run any more. */
interface Asked {
  stop: boolean;
  run?: ReturnType<typeof askForRun>;
}

interface AgentPlannerChatPanelProps {
  initialIntent?: string;
  conversationId: string | null;
  onConversationCreated?: (id: string) => void;
  onUsePrompt?: (prompt: PlannedPrompt) => void;
  /** False while another panel is shown in its place. */
  active?: boolean;
}

interface ChatLine {
  role: 'user' | 'assistant';
  content: string;
  /** The tools that the person ticked for this answer, and what it was made from. Not known in an older conversation. */
  tools?: PlannerRecommendedTool[];
  analysis?: PlannerAnalysis;
}

const PHASES: Record<string, string> = {
  prompt_generator: 'Generating Prompt',
  analysis: 'Analyzing Intent',
  synthesis: 'Synthesizing Prompt',
};

/** The open conversation is not as it is on the screen. */
const OUT_OF_DATE = new Set(['thread_busy', 'choice_not_open']);

const NOT_FOLLOWED = 'This run can no longer be followed here, so its saved messages are shown.';

/** With this answer at the end, also when it was saved and read already. */
function withAnswer(lines: ChatLine[], answer: ChatLine): ChatLine[] {
  const last = lines[lines.length - 1];
  const isThere = last?.role === 'assistant' && last.content === answer.content;
  return [...(isThere ? lines.slice(0, -1) : lines), answer];
}

/**
 * Shows what the planner does on the server, which keeps the conversation. Without this page its run goes on, and it is
 * followed again when the conversation is opened.
 */
export default function AgentPlannerChatPanel({
  initialIntent = '',
  conversationId,
  onConversationCreated,
  onUsePrompt,
  active = true,
}: AgentPlannerChatPanelProps) {
  const [messages, setMessages] = useState<ChatLine[]>([]);
  const [input, setInput] = useState(initialIntent);
  const [running, setRunning] = useState(false);
  const [isQueued, setQueued] = useState(false);
  const [connection, setConnection] = useState<RunConnection>('open');
  const [phase, setPhase] = useState('');
  const [phaseLog, setPhaseLog] = useState<string[]>([]);
  const [loadingHistory, setLoadingHistory] = useState(false);
  const [isNotLoaded, setNotLoaded] = useState(false);
  const [toolSelection, setToolSelection] = useState<PlannerToolSelection | null>(null);
  const [selectedToolSet, setSelectedToolSet] = useState<Set<string>>(new Set());
  /** Why the last request gave nothing. */
  const [problem, setProblem] = useState('');
  const [notice, setNotice] = useState('');
  const scrollRef = useRef<HTMLDivElement>(null);
  const autoStartedRef = useRef(false);
  /** Ends the reading for the conversation on the screen: its history, its request and its run. */
  const readingRef = useRef(new AbortController());
  /** The conversation on the screen. Null for a new one, undefined for none yet. */
  const shownRef = useRef<string | null>();
  const runIdRef = useRef<string | null>(null);
  const startRef = useRef<Asked>({ stop: false });
  const onCreatedRef = useRef(onConversationCreated);
  onCreatedRef.current = onConversationCreated;

  const { stopping, stop, reset } = useStop({
    isWaiting: () => false,
    onStopped: () => {},
    onLeave: setProblem,
    onMessage: (text, failed) => (failed ? setProblem(text) : setNotice(text)),
  });

  const waitsForPlace = useWaitsForPlace(running && isQueued && connection === 'open');
  const last = messages[messages.length - 1];
  const analysis = toolSelection?.analysis ?? last?.analysis;
  const proposedTools = toolSelection?.recommended_tools ?? [];
  const usedTools = last?.tools ?? [];

  useLayoutEffect(() => {
    if (scrollRef.current) scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
  }, [messages, phaseLog, problem, notice, toolSelection]);

  const newReading = useCallback(() => {
    readingRef.current.abort();
    readingRef.current = new AbortController();
    return readingRef.current.signal;
  }, []);

  const choose = useCallback((selection: PlannerToolSelection | null) => {
    setToolSelection(selection);
    setSelectedToolSet(new Set(selection?.recommended_tools?.map((t) => t.name)));
  }, []);

  /** `intent` is what was sent. It goes back into the box when the server has taken nothing. */
  const fail = useCallback((reason: { message?: string; content?: string }, intent = '') => {
    setRunning(false);
    setProblem(mayHaveBegun(reason) ? LOST_REQUEST : reason.content || reason.message || 'The planner failed.');
    if (!intent || !tookNothing(reason)) return;
    setMessages((prev) => (prev[prev.length - 1]?.role === 'user' ? prev.slice(0, -1) : prev));
    setInput((now) => now || intent);
  }, []);

  const loadRef = useRef<(id: string, isUnseen?: boolean) => void>(() => {});

  /** Follows a run from its first event. */
  const follow = useCallback((runId: string, id: string, signal: AbortSignal, intent?: string) => {
    runIdRef.current = runId;
    setRunning(true);
    setQueued(true);
    setConnection('open');
    setPhase('');
    setPhaseLog([]);
    let hasResult = false;
    const end = lookForEnd(runId, () => loadRef.current(id, true), Date.now());
    const log = (line: string) => setPhaseLog((prev) => [...prev, line]);
    const onEvent = (event: AgentPlannerStreamEvent) => {
      end.onEvent(event.type);
      setQueued(false);
      if (event.type === 'phase_start') {
        setPhase(event.phase || '');
        log(`Start: ${event.phase || 'unknown'}`);
      } else if (event.type === 'phase_update') {
        if (event.content) log(event.content);
      } else if (event.type === 'phase_done') {
        log(`Done: ${event.phase || 'unknown'}`);
      } else if (event.type === 'awaiting_tool_selection') {
        hasResult = true;
        choose(event);
      } else if (event.type === 'result' && event.content) {
        hasResult = true;
        choose(null);
        const answer: ChatLine = {
          role: 'assistant', content: event.content, tools: event.recommended_tools, analysis: event.analysis,
        };
        setMessages((prev) => withAnswer(prev, answer));
      } else if (event.type === 'terminated') {
        setNotice(event.message || 'This was stopped.');
      } else if (event.type === 'error') {
        fail(event, intent);
      }
      if (!isLastEvent(event.type)) return;
      reset();
      setRunning(false);
      // It was stopped when its result was saved already.
      if (event.type === 'done' && !hasResult) loadRef.current(id);
    };
    const controller = followRun(runId, (event) => onEvent(event as AgentPlannerStreamEvent), fail, undefined, undefined, (next) => {
      setConnection(next);
      end.onConnection(next, signal);
    });
    signal.addEventListener('abort', () => controller.abort());
  }, [choose, fail, reset]);

  /** Reads a conversation, and the run or the choice of tools that is open in it. `isUnseen`: its run ended meanwhile. */
  const load = useCallback((id: string, isUnseen = false) => {
    const signal = newReading();
    setRunning(false);
    setNotLoaded(false);
    setLoadingHistory(true);
    getPlannerConversation(id).then((conv: PlannerConversation) => {
      if (signal.aborted) return;
      setLoadingHistory(false);
      // A choice of tools is shown as such while it is open, and how the last run ended below it.
      const lines = conv.messages.filter((m) => m.metadata?.type !== 'tool_selection');
      const end = lines[lines.length - 1]?.metadata?.type;
      if (end === 'error') setProblem(lines.pop()!.content);
      if (end === 'stopped') setNotice(lines.pop()!.content);
      setMessages(lines.map(({ role, content, metadata }) => ({
        role, content, tools: metadata?.recommended_tools, analysis: metadata?.analysis,
      })));
      choose(conv.tool_selection ?? null);
      if (conv.running_run_id) follow(conv.running_run_id, id, signal);
      else if (isUnseen && !conv.tool_selection && !end) setNotice(NOT_FOLLOWED);
    }, (err: Error) => {
      if (signal.aborted) return;
      setLoadingHistory(false);
      setNotLoaded(true);
      setProblem(err.message || 'The conversation could not be loaded.');
    });
  }, [choose, follow, newReading]);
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
    choose(null);
    setPhaseLog([]);
    setProblem('');
    setNotice('');
    if (conversationId) load(conversationId);
  }, [conversationId, choose, load, newReading, reset]);

  useEffect(() => () => {
    readingRef.current.abort();
    shownRef.current = undefined;
  }, []);

  /** Asks the server for a run, once, and follows it. */
  const ask = useCallback(async (request: AgentPlannerRequest, isNewIntent: boolean) => {
    const signal = newReading();
    const starting: Asked = { stop: false };
    const intent = isNewIntent ? request.intent : undefined;
    const askedIn = shownRef.current ?? null;
    startRef.current = starting;
    runIdRef.current = null;
    reset();
    setRunning(true);
    setQueued(false);
    setConnection('open');
    setPhase('');
    setPhaseLog([]);
    setProblem('');
    setNotice('');
    try {
      starting.run = askForRun(
        (requestId) => startAgentPlanner(request, askedIn, requestId),
        // A stop that was pressed is also for a request whose panel is closed.
        () => !signal.aborted || starting.stop,
        () => setConnection('unsent'),
      );
      const run = await starting.run;
      if (!run || signal.aborted) return;
      const id = run.conversation_id!;
      shownRef.current = id;
      if (id !== askedIn) onCreatedRef.current?.(id);
      follow(run.run_id, id, signal, intent);
    } catch (err) {
      if (!signal.aborted) {
        reset();
        fail(err as Error, intent);
        // For example one from another tab.
        if (askedIn && OUT_OF_DATE.has((err as { code?: string }).code ?? '')) loadRef.current(askedIn);
      } else if (intent && tookNothing(err)) setInput((now) => now || intent);
    }
  }, [fail, follow, newReading, reset]);

  const runPlanner = useCallback((text: string) => {
    const intent = text.trim();
    if (!intent || running || loadingHistory) return;
    choose(null);
    setMessages((prev) => [...prev, { role: 'user', content: intent }]);
    setInput('');
    void ask({ intent, include_tool_recommendations: true }, true);
  }, [ask, choose, loadingHistory, running]);

  const runPlannerSynthesis = () => {
    const intent = messages.filter((m) => m.role === 'user').pop()?.content;
    if (!toolSelection || running || !intent) return;
    void ask({
      intent,
      include_tool_recommendations: true,
      selected_tool_names: Array.from(selectedToolSet),
    }, false);
  };

  useEffect(() => {
    if (!initialIntent.trim() || autoStartedRef.current) return;
    // Not from an effect that React runs twice: the first request would be one that nobody follows.
    const timer = setTimeout(() => {
      autoStartedRef.current = true;
      runPlanner(initialIntent);
    });
    return () => clearTimeout(timer);
  }, [initialIntent, runPlanner]);

  const handleStop = () => {
    const runId = runIdRef.current;
    setProblem('');
    if (runId) void stop(() => sendStop(() => terminateRun(runId)));
    else {
      const asked = startRef.current;
      asked.stop = true;
      void stop(() => stopAsked(asked.run, terminateRun));
    }
  };

  const toggleTool = (name: string) => {
    setSelectedToolSet((prev) => {
      const n = new Set(prev);
      if (n.has(name)) n.delete(name);
      else n.add(name);
      return n;
    });
  };

  const selectAllTools = () => {
    setSelectedToolSet(new Set(proposedTools.map((t) => t.name)));
  };

  const clearAllTools = () => {
    setSelectedToolSet(new Set());
  };

  return (
    <div className="flex flex-col h-full bg-spotify-darkgray rounded-lg border border-spotify-gray">
      {active && <KeptText text={input} setText={setInput} />}
      <div className="px-4 py-2 border-b border-spotify-gray flex items-center justify-between">
        <div className="flex items-center gap-2">
          <Bot size={14} className="text-spotify-green" />
          <span className="text-xs font-medium text-spotify-white">Agent Planner</span>
          {/* Always there, so that a change in it is read aloud. */}
          <span role={active ? 'status' : undefined} className="text-xs text-spotify-green flex items-center gap-1">
            {running && (
              <>
                <Loader2 size={12} aria-hidden className="shrink-0 animate-spin motion-reduce:animate-none" />
                {waitsForPlace ? WAITS_FOR_PLACE : PHASES[phase] || phase || 'Thinking…'}
              </>
            )}
          </span>
        </div>
        {messages.length > 0 && (
          <ConversationExportMenu
            messages={messages.map((m) => ({ role: m.role, content: m.content }))}
          />
        )}
      </div>

      <div ref={scrollRef} className="flex-1 overflow-y-auto px-4 py-3 space-y-3 min-h-0">
        {loadingHistory && (
          <div role="status" className="flex items-center justify-center gap-2 py-4 text-xs text-spotify-silver">
            <Loader2 size={16} aria-hidden className="animate-spin" />
            Loading the conversation...
          </div>
        )}
        {messages.map((msg, idx) => {
          const planned = onUsePrompt && msg.role === 'assistant' ? parsePlannedPrompt(msg.content) : null;
          return (
          <div key={idx} className={`flex gap-2 ${msg.role === 'user' ? 'justify-end' : 'justify-start'}`}>
            {msg.role === 'assistant' && <Bot size={14} className="text-spotify-green mt-0.5 shrink-0" />}
            <div
              className={`max-w-[85%] rounded-lg px-3 py-2 text-sm ${
                msg.role === 'user'
                  ? 'bg-spotify-green/20 text-spotify-white whitespace-pre-wrap'
                  : 'bg-spotify-gray/50 text-spotify-white'
              }`}
            >
              {msg.role === 'assistant' ? (
                <>
                  <ChatMarkdown content={msg.content} className="max-w-none break-words text-sm leading-relaxed" />
                  {msg.content.trim() && (
                    <div className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-1.5">
                      {planned && (
                        <Button
                          size="sm"
                          type="button"
                          onClick={() => onUsePrompt?.({ ...planned, tools: msg.tools?.map((t) => t.name) ?? planned.tools })}
                        >
                          <ClipboardCheck size={12} />
                          Use this prompt
                        </Button>
                      )}
                      <MessageExportMenu markdown={msg.content} />
                    </div>
                  )}
                </>
              ) : (
                msg.content
              )}
            </div>
            {msg.role === 'user' && <User size={14} className="text-spotify-silver mt-0.5" />}
          </div>
          );
        })}

        {phaseLog.length > 0 && (
          <div className="rounded-lg border border-spotify-gray/40 bg-spotify-gray/30 p-2">
            <p className="text-[11px] text-spotify-lightgray mb-1">Reasoning progress</p>
            <div className="space-y-1">
              {phaseLog.map((line, idx) => (
                <p key={idx} className="text-[11px] text-spotify-silver">{line}</p>
              ))}
            </div>
          </div>
        )}

        {toolSelection && (
          <div className="rounded-lg border border-spotify-green/40 bg-spotify-green/10 p-3 space-y-3">
            <div className="flex items-center gap-1.5">
              <Wrench size={12} className="text-spotify-green" />
              <p className="text-xs font-medium text-spotify-green">Confirm MCP tools</p>
            </div>
            <p className="text-[11px] text-spotify-silver">{toolSelection.message || 'Select which MCP tools to include in the agent prompt, then confirm.'}</p>
            <div className="space-y-2 max-h-48 overflow-y-auto">
              {proposedTools.length === 0 ? (
                <p className="text-[11px] text-spotify-silver">
                  No tools were proposed for this intent. You can still generate a prompt without MCP tools.
                </p>
              ) : (
                proposedTools.map((tool) => (
                <label
                  key={tool.name}
                  className="flex items-start gap-2 cursor-pointer rounded border border-spotify-gray/40 bg-spotify-darkgray/50 p-2"
                >
                  <input
                    type="checkbox"
                    className="mt-0.5"
                    checked={selectedToolSet.has(tool.name)}
                    onChange={() => toggleTool(tool.name)}
                  />
                  <span className="flex flex-col gap-0.5 min-w-0">
                    <span className="text-[11px] font-medium text-spotify-white">{tool.name}</span>
                    <span className="text-[11px] text-spotify-silver">{tool.reason}</span>
                  </span>
                </label>
                ))
              )}
            </div>
            <div className="flex flex-wrap gap-2">
              <Button size="sm" variant="secondary" type="button" onClick={selectAllTools}>
                Select all
              </Button>
              <Button size="sm" variant="secondary" type="button" onClick={clearAllTools}>
                Clear all
              </Button>
              <Button
                size="sm"
                type="button"
                onClick={runPlannerSynthesis}
                disabled={running}
              >
                Generate prompt
              </Button>
            </div>
          </div>
        )}

        {analysis && (
          <div className="rounded-lg border border-spotify-gray/40 bg-spotify-gray/20 p-3 space-y-2">
            <p className="text-xs font-medium text-spotify-lightgray">Analysis</p>
            <div className="space-y-1.5">
              <div>
                <span className="text-[11px] text-spotify-silver font-medium">Logic Archetype: </span>
                <span className="text-[11px] text-spotify-green">{analysis.logic_archetype.replace(/_/g, ' ')}</span>
              </div>
              {analysis.failure_points.length > 0 && (
                <div>
                  <p className="text-[11px] text-spotify-silver font-medium mb-0.5">Critical Failure Points:</p>
                  <ul className="list-disc list-inside space-y-0.5">
                    {analysis.failure_points.map((fp, i) => (
                      <li key={i} className="text-[11px] text-spotify-silver">{fp}</li>
                    ))}
                  </ul>
                </div>
              )}
              {analysis.negative_constraints.length > 0 && (
                <div>
                  <p className="text-[11px] text-spotify-silver font-medium mb-0.5">Negative Constraints:</p>
                  <ul className="list-disc list-inside space-y-0.5">
                    {analysis.negative_constraints.map((nc, i) => (
                      <li key={i} className="text-[11px] text-spotify-silver">{nc}</li>
                    ))}
                  </ul>
                </div>
              )}
            </div>
          </div>
        )}

        {!toolSelection && usedTools.length > 0 && (
          <div className="rounded-lg border border-spotify-green/30 bg-spotify-green/5 p-3 space-y-2">
            <div className="flex items-center gap-1.5">
              <Wrench size={12} className="text-spotify-green" />
              <p className="text-xs font-medium text-spotify-green">Tools in this prompt</p>
            </div>
            <div className="space-y-1.5">
              {usedTools.map((tool, idx) => (
                <div key={idx} className="flex flex-col gap-0.5">
                  <span className="text-[11px] font-medium text-spotify-white">{tool.name}</span>
                  <span className="text-[11px] text-spotify-silver">{tool.reason}</span>
                </div>
              ))}
            </div>
          </div>
        )}

        {running && (
          <LostConnection connection={connection} goesOn="The planner keeps working on the server." isHidden={!active} />
        )}
        {notice && <p role="status" className="text-xs text-spotify-silver">{notice}</p>}
        {problem && <p role="alert" className="text-sm text-spotify-red break-words">{problem}</p>}
        {isNotLoaded && conversationId && (
          <Button
            size="sm"
            variant="secondary"
            onClick={() => {
              setProblem('');
              load(conversationId);
            }}
          >
            Try again
          </Button>
        )}
      </div>

      <div className="px-4 py-3 border-t border-spotify-gray flex items-center gap-2">
        <input
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && !e.shiftKey) {
              e.preventDefault();
              runPlanner(input);
            }
          }}
          aria-label="What the agent should do"
          placeholder="Describe what the agent should do..."
          className="flex-1 spotify-input text-sm"
          disabled={running || loadingHistory || isNotLoaded || !!toolSelection}
        />
        {running ? (
          <Button size="sm" variant="danger" onClick={firstPress(handleStop)} disabled={stopping}>
            {stopping ? 'Stopping...' : 'Stop'}
          </Button>
        ) : (
          <Button
            size="sm"
            onClick={() => runPlanner(input)}
            disabled={!input.trim() || loadingHistory || isNotLoaded || !!toolSelection}
          >
            <Send size={12} />
            Generate
          </Button>
        )}
      </div>
    </div>
  );
}
