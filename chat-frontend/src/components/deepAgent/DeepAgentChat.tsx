import { useRef, useEffect, useState, useCallback, type KeyboardEvent } from 'react';
import { Send, Loader2, Bot, User, AlertCircle, RotateCcw, Square, ChevronDown, ChevronUp, HelpCircle } from 'lucide-react';
import { useDeepAgentStore, type DeepAgentChatMessage } from '../../stores/deepAgentStore';
import MarkdownContent from '../shared/MarkdownContent';
import MessageExportMenu from '../shared/MessageExportMenu';
import PlanCard from './PlanCard';
import StepWaits from './StepWaits';
import Button from '../shared/Button';
import { terminateDeepAgentRun } from '../../api/deepAgent';
import { useStop } from '../../hooks/useStop';
import { useKeptText } from '../../hooks/useKeptText';

function safeString(value: unknown): string {
  if (value == null) return '';
  if (typeof value === 'string') return value;
  if (typeof value === 'number' || typeof value === 'boolean') return String(value);
  try {
    return JSON.stringify(value, null, 2);
  } catch {
    return String(value);
  }
}

/** How many steps of a plan worked, and how many it has, as its end says. Old ends do not. */
function stepsOf(message?: DeepAgentChatMessage): { count?: number; total?: number } {
  const { completed_count, step_count } = (message?.metadata ?? {}) as { completed_count?: number; step_count?: number };
  return { count: completed_count, total: step_count };
}

export default function DeepAgentChat() {
  const messages = useDeepAgentStore((s) => s.messages);
  const planStatus = useDeepAgentStore((s) => s.planStatus);
  const running = useDeepAgentStore((s) => s.running);
  const streamingContent = useDeepAgentStore((s) => s.streamingContent);
  const activeStep = useDeepAgentStore((s) => s.activeStep);
  const error = useDeepAgentStore((s) => s.error);
  const currentPlan = useDeepAgentStore((s) => s.currentPlan);
  const sendMessage = useDeepAgentStore((s) => s.sendMessage);
  const reset = useDeepAgentStore((s) => s.reset);
  const runId = useDeepAgentStore((s) => s.runId);
  const conversationId = useDeepAgentStore((s) => s.conversationId);
  const loadConversation = useDeepAgentStore((s) => s.loadConversation);
  const waiting = useDeepAgentStore((s) => s.waiting);
  const leaveWaiting = useDeepAgentStore((s) => s.leaveWaiting);

  /** Whether the plan said so itself. One that cannot be followed any more did not. */
  const last = messages[messages.length - 1];
  const hasEnded = last?.messageType === 'execution_done';
  /** The plan went on after a step that failed, so it can end without all of them. */
  const { count = 0, total = 0 } = stepsOf(last);
  const isIncomplete = hasEnded && count < total;

  const planIds = messages.filter((m) => m.messageType === 'plan').map((m) => m.id);
  /** Their place in the conversation, when there are several. */
  const planNumber = (id: string | undefined) => (planIds.length > 1 && id ? planIds.indexOf(id) + 1 : 0);

  const [notice, setNotice] = useState({ text: '', failed: false });
  const { stopping, stop, reset: forgetStop } = useStop({
    isWaiting: () => !!waiting,
    onStopped: () => {}, // its last event says it, with what may be partly done
    onLeave: (text) => {
      leaveWaiting(true);
      setNotice({ text, failed: false });
    },
    onMessage: (text, failed) => setNotice({ text, failed }),
  });
  const handleStop = () => {
    if (!runId) return;
    setNotice({ text: '', failed: false });
    void stop(() => terminateDeepAgentRun(runId));
  };

  useEffect(() => {
    if (!running) forgetStop();
  }, [running, forgetStop]);

  const [inputText, setInputText] = useState('');
  useKeptText(inputText, setInputText);
  const bottomRef = useRef<HTMLDivElement>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages, streamingContent]);

  useEffect(() => {
    // The stream was lost, the plan was left or could not be loaded: the server may know more by now.
    const isNotLoaded = planStatus === 'error' && messages.length === 0;
    const wasLost = planStatus === 'left' || isNotLoaded || (!!runId && (planStatus === 'unknown' || planStatus === 'error'));
    if (conversationId && wasLost) void loadConversation(conversationId);
    // Only when the page is opened again.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const canSend = inputText.trim().length > 0 && !running;

  const handleSend = useCallback(() => {
    if (!canSend) return;
    sendMessage(inputText.trim());
    setInputText('');
    setTimeout(() => textareaRef.current?.focus(), 0);
  }, [canSend, inputText, sendMessage]);

  const handleKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      handleSend();
    }
  };

  const showInput =
    (planStatus === 'idle' && !conversationId) ||
    planStatus === 'done' ||
    planStatus === 'stopped' ||
    planStatus === 'left' ||
    planStatus === 'unknown' ||
    planStatus === 'error' ||
    planStatus === 'awaiting_clarification' ||
    planStatus === 'awaiting_step_clarification';

  return (
    <div className="flex flex-col h-full">
      {/* Header */}
      <div className="flex items-center justify-between px-4 py-3 low:py-0.5 border-b border-spotify-gray">
        <div className="flex items-center gap-2">
          <Bot size={18} className="text-spotify-green" />
          <span className="text-sm font-medium text-spotify-white">Deep Agent</span>
          {planStatus !== 'idle' && (
            <span className="text-[11px] px-2 py-0.5 rounded-full bg-spotify-gray text-spotify-silver">
              {planStatus === 'planning' && 'Planning...'}
              {planStatus === 'awaiting_approval' && 'Awaiting approval'}
              {planStatus === 'awaiting_clarification' && 'Needs clarification'}
              {planStatus === 'awaiting_step_clarification' && 'Agent needs info'}
              {planStatus === 'executing' && (waiting ? 'Waiting for a reviewer' : 'Executing...')}
              {planStatus === 'done' && (isIncomplete ? 'Not complete' : hasEnded ? 'Complete' : 'Ended')}
              {planStatus === 'stopped' && 'Stopped'}
              {planStatus === 'left' && 'Waiting for a reviewer'}
              {planStatus === 'unknown' && 'Not known'}
              {planStatus === 'error' && 'Error'}
            </span>
          )}
        </div>
        <button
          type="button"
          onClick={reset}
          className="flex min-h-[44px] md:min-h-0 items-center gap-1.5 px-3 py-1.5 rounded-lg
            focus:outline-none focus-visible:ring-2 focus-visible:ring-spotify-green
            text-xs text-spotify-silver hover:text-spotify-white
            hover:bg-spotify-gray/30 transition-colors"
        >
          <RotateCcw size={12} aria-hidden />
          New
        </button>
      </div>

      {/* Messages */}
      <div className="flex-1 overflow-y-auto px-4 py-4 space-y-4">
        {messages.map((msg) => (
          <MessageBubble
            key={msg.id}
            message={msg}
            isNewestPlan={msg.id === planIds[planIds.length - 1]}
            planNumber={planNumber(msg.planMessageId ?? msg.id)}
          />
        ))}

        {/* Step progress indicator during execution */}
        {planStatus === 'executing' && activeStep !== null && (
          <div className="flex items-start gap-3">
            <div className="shrink-0 w-7 h-7 rounded-full bg-spotify-green/20
              flex items-center justify-center">
              <Loader2 size={14} className="text-spotify-green animate-spin" />
            </div>
            <div className="min-w-0 flex-1">
              <div className="text-sm text-spotify-silver">
                Running step {activeStep}...
                <span className="inline-block w-1.5 h-4 bg-spotify-green/60 animate-pulse ml-1" />
              </div>
            </div>
          </div>
        )}

        {/* Planning spinner */}
        {planStatus === 'planning' && !streamingContent && (
          <div className="flex items-center gap-2 text-spotify-silver text-sm">
            <Loader2 size={16} className="animate-spin text-spotify-green" />
            Analyzing your request and planning execution...
          </div>
        )}

        {/* Execution spinner when between steps */}
        {planStatus === 'executing' && activeStep === null && !waiting && (
          <div className="flex items-center gap-2 text-spotify-silver text-sm">
            <Loader2 size={16} className="animate-spin text-spotify-green" />
            Executing plan...
          </div>
        )}

        {planStatus === 'executing' && runId && !waiting && (
          <Button size="sm" variant="secondary" onClick={handleStop} disabled={stopping}>
            <Square size={12} aria-hidden /> {stopping ? 'Stopping...' : 'Stop'}
          </Button>
        )}

        {waiting && <StepWaits waiting={waiting} stopping={stopping} onStop={handleStop} onLeave={() => leaveWaiting()} />}

        {planStatus === 'left' && (
          <p role="status" className="text-sm text-spotify-silver">
            You left this plan. It goes on by itself after the answer. Open it again to see the rest.
          </p>
        )}

        {planStatus === 'unknown' && (
          <div role="status" className="flex flex-wrap items-center gap-3 text-sm text-spotify-silver">
            <p>It is not known whether this plan is still at work or has ended.</p>
            <Button size="sm" variant="secondary" onClick={() => conversationId && void loadConversation(conversationId)}>
              Check again
            </Button>
          </div>
        )}

        {notice.text && (
          <p role={notice.failed ? 'alert' : 'status'} className={`text-sm ${notice.failed ? 'text-spotify-red' : 'text-spotify-silver'}`}>
            {notice.text}
          </p>
        )}

        {/* Error display */}
        {error && (
          <div role="alert" className="flex items-start gap-2 p-3 rounded-lg bg-red-500/10 border border-red-500/20">
            <AlertCircle size={16} className="text-red-400 shrink-0 mt-0.5" aria-hidden />
            <p className="text-xs text-red-400">{error}</p>
          </div>
        )}
        {error && conversationId && messages.length === 0 && (
          <Button size="sm" variant="secondary" onClick={() => void loadConversation(conversationId)}>Try again</Button>
        )}

        <div ref={bottomRef} />
      </div>

      {/* Input for follow-up after completion or error */}
      {showInput && (
        <div className="px-4 pb-4 pt-2 low:pb-2 border-t border-spotify-gray">
          <div className="rounded-2xl border border-spotify-gray bg-spotify-darkgray px-4 py-3
            has-[textarea:focus-visible]:ring-2 has-[textarea:focus-visible]:ring-spotify-green">
            <textarea
              ref={textareaRef}
              value={inputText}
              onChange={(e) => setInputText(e.target.value)}
              onKeyDown={handleKeyDown}
              placeholder={
                planStatus === 'awaiting_clarification'
                  ? 'Answer the questions above to continue...'
                  : planStatus === 'awaiting_step_clarification'
                    ? 'Provide the requested information to continue execution...'
                    : 'Ask a follow-up or start a new task...'
              }
              aria-label="Message"
              rows={1}
              className="w-full resize-none min-h-[36px] max-h-[100px] py-1 px-1
                bg-transparent text-spotify-white placeholder-spotify-lightgray
                focus:outline-none text-sm"
            />
            {inputText.trim() && (
              <div className="flex justify-end pt-1">
                <button
                  type="button"
                  aria-label="Send"
                  onClick={handleSend}
                  disabled={!canSend}
                  className="shrink-0 w-11 h-11 md:w-8 md:h-8 flex items-center justify-center rounded-full
                    focus:outline-none focus-visible:ring-2 focus-visible:ring-spotify-green focus-visible:ring-offset-2
                    bg-spotify-green text-white
                    hover:bg-spotify-green-light active:scale-95
                    disabled:opacity-50 disabled:pointer-events-none
                    transition-opacity duration-200"
                >
                  <Send size={14} aria-hidden />
                </button>
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}

interface MessageBubbleProps {
  message: DeepAgentChatMessage;
  isNewestPlan: boolean;
  /** Of the plan that this is, or whose end this is. 0 without one, or when it is the only one. */
  planNumber: number;
}

function MessageBubble({ message, isNewestPlan, planNumber }: MessageBubbleProps) {
  const [showRawOutput, setShowRawOutput] = useState(false);

  if (message.messageType === 'plan' && message.plan) {
    return (
      <div className="flex items-start gap-3">
        <div className="shrink-0 w-7 h-7 rounded-full bg-spotify-green/20
          flex items-center justify-center">
          <Bot size={14} className="text-spotify-green" />
        </div>
        <div className="min-w-0 flex-1">
          <PlanCard plan={message.plan} isNewest={isNewestPlan} number={planNumber} />
        </div>
      </div>
    );
  }

  if (message.messageType === 'clarification') {
    return (
      <div className="flex items-start gap-3">
        <div className="shrink-0 w-7 h-7 rounded-full bg-amber-500/20
          flex items-center justify-center">
          <Bot size={14} className="text-amber-400" />
        </div>
        <div className="min-w-0 max-w-[80%] rounded-xl px-4 py-3 bg-amber-500/10 border border-amber-500/20">
          <p className="text-sm text-spotify-silver mb-2 break-words">{safeString(message.content)}</p>
          {message.questions && message.questions.length > 0 && (
            <ul className="space-y-1.5">
              {message.questions.map((q, i) => (
                <li
                  key={i}
                  className="text-sm text-spotify-white flex items-start gap-2"
                >
                  <span className="shrink-0 w-5 h-5 rounded-full bg-amber-500/20
                    flex items-center justify-center text-[10px] text-amber-400 font-medium mt-0.5">
                    {i + 1}
                  </span>
                  <span className="min-w-0 break-words">{safeString(q)}</span>
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>
    );
  }

  if (message.messageType === 'step_clarification') {
    return (
      <div className="flex items-start gap-3">
        <div className="shrink-0 w-7 h-7 rounded-full bg-amber-500/20
          flex items-center justify-center">
          <HelpCircle size={14} className="text-amber-400" />
        </div>
        <div className="min-w-0 max-w-[85%] rounded-xl px-4 py-3 bg-amber-500/10 border border-amber-500/20">
          {message.metadata?.step != null && (
            <div className="text-[10px] text-amber-400 mb-1.5 font-medium">
              Step {String(message.metadata.step)} — {String(message.metadata.agent_name || 'Agent')} needs more information
            </div>
          )}
          <p className="text-sm text-spotify-silver mb-2 break-words">{safeString(message.content)}</p>
          {message.questions && message.questions.length > 0 && (
            <ul className="space-y-1.5">
              {message.questions.map((q, i) => (
                <li
                  key={i}
                  className="text-sm text-spotify-white flex items-start gap-2"
                >
                  <span className="shrink-0 w-5 h-5 rounded-full bg-amber-500/20
                    flex items-center justify-center text-[10px] text-amber-400 font-medium mt-0.5">
                    {i + 1}
                  </span>
                  <span className="min-w-0 break-words">{safeString(q)}</span>
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>
    );
  }

  if (message.messageType === 'execution_done') {
    const { count, total } = stepsOf(message);
    const allDone = count != null && total != null && count >= total;
    return (
      <div className="flex items-start gap-2 py-1.5 px-3 rounded-lg bg-spotify-gray/30 text-xs text-spotify-silver">
        <div className={`shrink-0 w-2 h-2 mt-1 rounded-full ${allDone ? 'bg-spotify-green' : 'bg-amber-400'}`} />
        {planNumber > 0 && <span className="shrink-0 font-medium">Plan {planNumber}:</span>}
        <MarkdownContent text={safeString(message.content)} className="min-w-0 flex-1 break-words text-sm" />
      </div>
    );
  }

  const isUser = message.role === 'user';
  const isSystem = message.role === 'system';
  const hasRawOutput = message.messageType === 'step_result' && message.rawOutput && message.rawOutput !== message.content;

  return (
    <div className={`flex items-start gap-3 ${isUser ? 'flex-row-reverse' : ''}`}>
      <div className={`shrink-0 w-7 h-7 rounded-full flex items-center justify-center ${
        isUser
          ? 'bg-spotify-green/30'
          : isSystem
            ? 'bg-red-500/20'
            : 'bg-spotify-green/20'
      }`}>
        {isUser ? (
          <User size={14} className="text-spotify-green" />
        ) : isSystem ? (
          <AlertCircle size={14} className="text-red-400" />
        ) : (
          <Bot size={14} className="text-spotify-green" />
        )}
      </div>
      <div className={`min-w-0 max-w-[85%] rounded-xl px-3 py-2 ${
        isUser
          ? 'bg-spotify-green/20 text-spotify-white'
          : isSystem
            ? 'bg-red-500/10 text-red-300'
            : 'bg-spotify-gray/50 text-spotify-silver'
      }`}>
        {message.messageType === 'step_result' && message.metadata?.step != null && (
          <div className="text-[10px] mb-1 font-medium flex items-center gap-1.5">
            {message.metadata.error === true ? (
              <span className="text-spotify-red">Step {String(message.metadata.step)} failed</span>
            ) : (
              <span className="text-spotify-green">Step {String(message.metadata.step)} result</span>
            )}
            {message.metadata?.went_idle === true && (
              <span className="text-amber-400">(partial — stopped, no progress)</span>
            )}
          </div>
        )}
        {isUser ? (
          <p className="text-sm whitespace-pre-wrap break-words">{safeString(message.content)}</p>
        ) : (
          <MarkdownContent text={safeString(message.content)} />
        )}
        {hasRawOutput && (
          <div className="mt-2 border-t border-spotify-gray/30 pt-1.5">
            <button
              type="button"
              aria-expanded={showRawOutput}
              onClick={() => setShowRawOutput(!showRawOutput)}
              className="flex min-h-[44px] md:min-h-0 items-center rounded
                focus:outline-none focus-visible:ring-2 focus-visible:ring-spotify-green gap-1 text-[11px] text-spotify-lightgray
                hover:text-spotify-silver transition-colors"
            >
              {showRawOutput ? <ChevronUp size={12} /> : <ChevronDown size={12} />}
              {showRawOutput ? 'Hide' : 'Show'} full output
            </button>
            {showRawOutput && (
              <div className="mt-1.5 p-2 rounded-lg bg-spotify-black/40 max-h-[400px] overflow-y-auto text-xs text-spotify-lightgray">
                <MarkdownContent text={safeString(message.rawOutput)} />
              </div>
            )}
          </div>
        )}
        {!isUser && !isSystem && safeString(message.content).trim() && (
          <div className="mt-1.5">
            <MessageExportMenu markdown={safeString(message.content)} />
          </div>
        )}
      </div>
    </div>
  );
}
