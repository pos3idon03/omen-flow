import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Bot, ClipboardCheck, Loader2, Send, User, Wrench } from 'lucide-react';
import Button from '../shared/Button';
import KeptText from './KeptText';
import ChatMarkdown from '../shared/ChatMarkdown';
import MessageExportMenu from '../shared/MessageExportMenu';
import ConversationExportMenu from '../shared/ConversationExportMenu';
import {
  streamAgentPlanner,
  getPlannerConversation,
  savePlannerMessage,
  createPlannerConversation,
} from '../../api/agents';
import { parsePlannedPrompt, type PlannedPrompt } from '../../utils/parsePlannedPrompt';
import { NO_LAST_EVENT } from '../../utils/failedRequest';
import type {
  AgentPlannerRequest,
  AgentPlannerStreamEvent,
  PlannerMessage,
  PlannerRecommendedTool,
  PlannerAnalysis,
} from '../../types/agent';
import { firstPress } from '../../utils/firstPress';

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
  /** The tools that the person ticked for this answer. Not known in an older conversation. */
  tools?: string[];
}

interface PendingToolSelection {
  message: string;
  plannerAnalysis: Record<string, unknown>;
  recommendedTools: PlannerRecommendedTool[];
}

/** After one of these nothing more has to come. */
const LAST_EVENTS = new Set<AgentPlannerStreamEvent['type']>(['awaiting_tool_selection', 'result', 'error', 'done']);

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
  const [phase, setPhase] = useState<string>('');
  const [phaseLog, setPhaseLog] = useState<string[]>([]);
  const [history, setHistory] = useState<PlannerMessage[]>([]);
  const [loadingHistory, setLoadingHistory] = useState(false);
  const [recommendedTools, setRecommendedTools] = useState<PlannerRecommendedTool[]>([]);
  const [analysis, setAnalysis] = useState<PlannerAnalysis | null>(null);
  const [toolSelection, setToolSelection] = useState<PendingToolSelection | null>(null);
  const [selectedToolSet, setSelectedToolSet] = useState<Set<string>>(new Set());
  /** Why the last request gave nothing. It is no answer, so it is not saved and not sent to the planner. */
  const [problem, setProblem] = useState<{ text: string; conversationId: string | null } | null>(null);
  const scrollRef = useRef<HTMLDivElement>(null);
  const controllerRef = useRef<AbortController | null>(null);
  const autoStartedRef = useRef(false);
  const activeConvIdRef = useRef<string | null>(conversationId);
  const lastIntentRef = useRef('');
  const historyRef = useRef<PlannerMessage[]>([]);

  activeConvIdRef.current = conversationId;

  useEffect(() => {
    historyRef.current = history;
  }, [history]);

  const phaseLabel = useMemo(() => {
    if (!phase) return '';
    if (phase === 'prompt_generator') return 'Generating Prompt';
    if (phase === 'analysis') return 'Analyzing Intent';
    if (phase === 'synthesis') return 'Synthesizing Prompt';
    return phase;
  }, [phase]);

  const scrollToBottom = useCallback(() => {
    if (scrollRef.current) {
      scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
    }
  }, []);

  useEffect(() => {
    scrollToBottom();
  }, [messages, phaseLog, problem, scrollToBottom, toolSelection]);

  useEffect(() => {
    if (!conversationId) {
      setMessages([]);
      setHistory([]);
      return;
    }
    let cancelled = false;
    setLoadingHistory(true);
    getPlannerConversation(conversationId)
      .then((conv) => {
        if (cancelled) return;
        const lines: ChatLine[] = conv.messages.map((m) => ({
          role: m.role,
          content: m.content,
        }));
        const hist: PlannerMessage[] = conv.messages.map((m) => ({
          role: m.role,
          content: m.content,
        }));
        setMessages(lines);
        setHistory(hist);
      })
      .catch(() => {
        if (!cancelled) {
          setMessages([]);
          setHistory([]);
        }
      })
      .finally(() => {
        if (!cancelled) setLoadingHistory(false);
      });
    return () => { cancelled = true; };
  }, [conversationId]);

  const persistMessage = useCallback(async (role: 'user' | 'assistant', content: string) => {
    let convId = activeConvIdRef.current;
    if (!convId) {
      try {
        const titlePreview = content.slice(0, 60) || 'New Planner Chat';
        const conv = await createPlannerConversation(titlePreview);
        convId = conv.id;
        activeConvIdRef.current = convId;
        onConversationCreated?.(convId);
      } catch {
        return;
      }
    }
    try {
      await savePlannerMessage(convId, { role, content });
    } catch {
      /* best effort */
    }
  }, [onConversationCreated]);

  const appendAssistant = useCallback((content: string, tools?: string[]) => {
    setMessages((prev) => [...prev, { role: 'assistant' as const, content, tools }]);
    setHistory((prev) => {
      const next: PlannerMessage[] = [...prev, { role: 'assistant', content }];
      historyRef.current = next;
      return next;
    });
    persistMessage('assistant', content);
  }, [persistMessage]);

  const fail = useCallback((text: string) => {
    setProblem({ text, conversationId: activeConvIdRef.current });
  }, []);

  const handleEvent = useCallback((event: AgentPlannerStreamEvent) => {
    if (event.type === 'phase_start') {
      setPhase(event.phase || '');
      setPhaseLog((prev) => [...prev, `Start: ${event.phase || 'unknown'}`]);
      return;
    }
    if (event.type === 'phase_update') {
      if (event.content) {
        setPhaseLog((prev) => [...prev, event.content || '']);
      }
      return;
    }
    if (event.type === 'phase_done') {
      setPhaseLog((prev) => [...prev, `Done: ${event.phase || 'unknown'}`]);
      return;
    }
    if (event.type === 'awaiting_tool_selection') {
      const rec = event.recommended_tools ?? [];
      setToolSelection({
        message: event.message || '',
        plannerAnalysis: event.planner_analysis ?? {},
        recommendedTools: rec,
      });
      setSelectedToolSet(new Set(rec.map((t) => t.name)));
      if (event.analysis) {
        setAnalysis(event.analysis);
      }
      setRunning(false);
      appendAssistant(
        `${event.message || 'Select which MCP tools to include in the agent prompt, then confirm.'}`,
      );
      return;
    }
    if (event.type === 'result' && event.content) {
      setToolSelection(null);
      appendAssistant(event.content, event.recommended_tools?.map((t) => t.name));
      if (event.recommended_tools?.length) {
        setRecommendedTools(event.recommended_tools);
      }
      if (event.analysis) {
        setAnalysis(event.analysis);
      }
      return;
    }
    if (event.type === 'error') {
      fail(event.content || 'The planner failed.');
    }
  }, [appendAssistant, fail]);

  const ask = useCallback((request: AgentPlannerRequest) => {
    let isOver = false;
    setProblem(null);
    controllerRef.current = streamAgentPlanner(
      request,
      (event) => {
        isOver ||= LAST_EVENTS.has(event.type);
        handleEvent(event);
      },
      (err) => {
        if (!isOver) fail(err.message);
        // The sign-in has ended: the text waits in the box for the next one.
        if ((err as { status?: number }).status === 401) setInput((now) => now || lastIntentRef.current);
        setRunning(false);
      },
      () => {
        if (!isOver) fail(NO_LAST_EVENT);
        setRunning(false);
      },
    );
  }, [fail, handleEvent]);

  const runPlanner = useCallback((intent: string) => {
    const trimmed = intent.trim();
    if (!trimmed || running) return;

    lastIntentRef.current = trimmed;
    setRunning(true);
    setPhase('');
    setPhaseLog([]);
    setRecommendedTools([]);
    setAnalysis(null);
    setToolSelection(null);
    const nextHistory = [...historyRef.current, { role: 'user' as const, content: trimmed }];
    setHistory(nextHistory);
    historyRef.current = nextHistory;
    setMessages((prev) => [...prev, { role: 'user' as const, content: trimmed }]);
    persistMessage('user', trimmed);
    setInput('');

    ask({ intent: trimmed, conversation_history: nextHistory, include_tool_recommendations: true });
  }, [ask, persistMessage, running]);

  const runPlannerSynthesis = useCallback(() => {
    if (!toolSelection || running) return;
    const intent = lastIntentRef.current.trim();
    if (!intent) return;

    setRunning(true);
    setPhase('');
    setPhaseLog([]);

    ask({
      intent,
      conversation_history: historyRef.current,
      include_tool_recommendations: true,
      planner_analysis: toolSelection.plannerAnalysis,
      selected_tool_names: Array.from(selectedToolSet),
    });
  }, [ask, running, selectedToolSet, toolSelection]);

  useEffect(() => {
    if (!initialIntent.trim() || autoStartedRef.current) return;
    autoStartedRef.current = true;
    runPlanner(initialIntent);
  }, [initialIntent, runPlanner]);

  const handleStop = () => {
    controllerRef.current?.abort();
    setRunning(false);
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
    if (!toolSelection) return;
    setSelectedToolSet(new Set(toolSelection.recommendedTools.map((t) => t.name)));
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
          {running && (
            <span className="text-[10px] text-spotify-green flex items-center gap-1">
              <Loader2 size={10} className="animate-spin" />
              {phaseLabel || 'Running'}
            </span>
          )}
        </div>
        {messages.length > 0 && (
          <ConversationExportMenu
            messages={messages.map((m) => ({ role: m.role, content: m.content }))}
          />
        )}
      </div>

      <div ref={scrollRef} className="flex-1 overflow-y-auto px-4 py-3 space-y-3 min-h-0">
        {loadingHistory && (
          <div className="flex justify-center py-4">
            <Loader2 size={16} className="animate-spin text-spotify-lightgray" />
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
                          onClick={() => onUsePrompt?.({ ...planned, tools: msg.tools ?? planned.tools })}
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
            <p className="text-[11px] text-spotify-silver">{toolSelection.message}</p>
            <div className="space-y-2 max-h-48 overflow-y-auto">
              {toolSelection.recommendedTools.length === 0 ? (
                <p className="text-[11px] text-spotify-silver">
                  No tools were proposed for this intent. You can still generate a prompt without MCP tools.
                </p>
              ) : (
                toolSelection.recommendedTools.map((tool) => (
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

        {!toolSelection && recommendedTools.length > 0 && (
          <div className="rounded-lg border border-spotify-green/30 bg-spotify-green/5 p-3 space-y-2">
            <div className="flex items-center gap-1.5">
              <Wrench size={12} className="text-spotify-green" />
              <p className="text-xs font-medium text-spotify-green">Tools in this prompt</p>
            </div>
            <div className="space-y-1.5">
              {recommendedTools.map((tool, idx) => (
                <div key={idx} className="flex flex-col gap-0.5">
                  <span className="text-[11px] font-medium text-spotify-white">{tool.name}</span>
                  <span className="text-[11px] text-spotify-silver">{tool.reason}</span>
                </div>
              ))}
            </div>
          </div>
        )}

        {problem && (!problem.conversationId || problem.conversationId === conversationId) && (
          <p role="alert" className="text-sm text-spotify-red break-words">{problem.text}</p>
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
          placeholder="Describe what the agent should do..."
          className="flex-1 spotify-input text-sm"
          disabled={running || !!toolSelection}
        />
        {running ? (
          <Button size="sm" variant="danger" onClick={firstPress(handleStop)}>Stop</Button>
        ) : (
          <Button
            size="sm"
            onClick={() => runPlanner(input)}
            disabled={!input.trim() || !!toolSelection}
          >
            <Send size={12} />
            Generate
          </Button>
        )}
      </div>
    </div>
  );
}
