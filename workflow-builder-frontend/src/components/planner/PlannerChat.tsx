import { useLayoutEffect, useRef, type ReactNode, type Ref } from 'react';
import { Bot, Loader2, Send, User } from 'lucide-react';
import KeptText from '../agents/KeptText';
import Button from '../shared/Button';
import ChatMarkdown from '../shared/ChatMarkdown';
import ConversationExportMenu from '../shared/ConversationExportMenu';
import LostConnection from '../shared/LostConnection';
import MessageExportMenu from '../shared/MessageExportMenu';
import type { PlannerChatState } from '../../hooks/usePlanner';
import { WAITS_FOR_PLACE } from '../../hooks/useWaitsForPlace';
import type { PlannerLine } from '../../types/planner';
import { firstPress } from '../../utils/firstPress';

interface PlannerChatProps<Line extends PlannerLine> {
  chat: PlannerChatState<Line>;
  title: string;
  /** What the planner does now. */
  doing: string;
  onSend: () => void;
  sendLabel: string;
  /** The name of the message box. */
  boxLabel: string;
  placeholder: string;
  boxRef?: Ref<HTMLTextAreaElement>;
  /** The box is a field of one line, or a larger one for a description. */
  isLarge?: boolean;
  /** Something else must be answered first. */
  isClosed?: boolean;
  /** Stands in a conversation without messages. */
  empty?: ReactNode;
  /** Beside the export of an answer. */
  actionsOf?: (line: Line) => ReactNode;
  /** Below an answer. */
  belowAnswer?: (line: Line) => ReactNode;
  /** Whether an answer has the whole width, for what stands below it. It is then shown from its beginning. */
  isWide?: (line: Line) => boolean;
  /** False while another panel is shown in its place. */
  active?: boolean;
  /** Below the messages. */
  children?: ReactNode;
}

/** The conversation of a planner, for the state of usePlanner. */
export default function PlannerChat<Line extends PlannerLine>({
  chat, title, doing, onSend, sendLabel, boxLabel, placeholder, boxRef, isLarge, isClosed = false, empty, actionsOf,
  belowAnswer, isWide, active = true, children,
}: PlannerChatProps<Line>) {
  const { messages, input, setInput, running, loadingHistory = false, isNotLoaded = false, problem, notice } = chat;
  const scrollRef = useRef<HTMLDivElement>(null);
  const lastRef = useRef<HTMLDivElement>(null);
  const last = messages[messages.length - 1];
  const isOff = loadingHistory || isNotLoaded || isClosed;

  useLayoutEffect(() => {
    if (!scrollRef.current) return;
    const fromTop = last && isWide?.(last) && !problem && !notice;
    scrollRef.current.scrollTop = fromTop ? lastRef.current?.offsetTop ?? 0 : scrollRef.current.scrollHeight;
    // eslint-disable-next-line react-hooks/exhaustive-deps -- when something is added, not when it is drawn again
  }, [messages, chat.progress, problem, notice, isClosed]);

  const box = {
    value: input,
    onChange: (e: { target: { value: string } }) => setInput(e.target.value),
    onKeyDown: (e: React.KeyboardEvent) => {
      if (e.key === 'Enter' && !e.shiftKey) {
        e.preventDefault();
        onSend();
      }
    },
    'aria-label': boxLabel,
    placeholder,
    disabled: running || isOff,
  };

  return (
    <div className="flex flex-col h-full bg-surface rounded-lg border border-line">
      {active && <KeptText text={input} setText={setInput} />}
      <div className="px-4 py-2 border-b border-line flex items-center justify-between">
        <div className="flex items-center gap-2">
          <Bot size={14} className="text-accent-ink" />
          <span className="text-xs font-medium text-ink">{title}</span>
          {/* Always there, so that a change in it is read aloud. */}
          <span role={active ? 'status' : undefined} className="text-xs text-accent-ink flex items-center gap-1">
            {running && (
              <>
                <Loader2 size={12} aria-hidden className="shrink-0 animate-spin motion-reduce:animate-none" />
                {chat.waitsForPlace ? WAITS_FOR_PLACE : doing || 'Thinking…'}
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

      <div ref={scrollRef} className="relative flex-1 overflow-y-auto px-4 py-3 space-y-3 min-h-0">
        {loadingHistory && (
          <div role="status" className="flex items-center justify-center gap-2 py-4 text-xs text-ink-muted">
            <Loader2 size={16} aria-hidden className="animate-spin" />
            Loading the conversation...
          </div>
        )}
        {messages.length === 0 && !running && !loadingHistory && !isNotLoaded && empty}
        {messages.map((msg, idx) => (
          <div key={idx} ref={msg === last ? lastRef : undefined} className={`flex gap-2 ${msg.role === 'user' ? 'justify-end' : 'justify-start'}`}>
            {msg.role === 'assistant' && !isWide?.(msg) && <Bot size={14} className="text-accent-ink mt-0.5 shrink-0" />}
            <div
              className={`text-sm text-ink ${isWide?.(msg) ? 'w-full min-w-0' : `max-w-[85%] rounded-lg px-3 py-2 ${
                msg.role === 'user' ? 'bg-accent-soft whitespace-pre-wrap' : 'bg-surface-sunken'}`}`}
            >
              {msg.role === 'assistant' ? (
                <>
                  {/* It can repeat what the person has pasted from anywhere. */}
                  <ChatMarkdown untrusted content={msg.content} className="max-w-none break-words text-sm leading-relaxed" />
                  {belowAnswer?.(msg)}
                  {msg.content.trim() && (
                    <div className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-1.5">
                      {actionsOf?.(msg)}
                      <MessageExportMenu markdown={msg.content} />
                    </div>
                  )}
                </>
              ) : (
                msg.content
              )}
            </div>
            {msg.role === 'user' && <User size={14} className="text-ink-muted mt-0.5" />}
          </div>
        ))}

        {children}

        {running && (
          <LostConnection connection={chat.connection ?? 'open'} goesOn="The planner keeps working on the server." isHidden={!active} />
        )}
        {notice && <p role="status" className="text-xs text-ink-muted">{notice}</p>}
        {problem && <p role="alert" className="text-sm text-danger break-words">{problem}</p>}
        {isNotLoaded && (
          <Button size="sm" variant="secondary" onClick={chat.tryAgain}>
            Try again
          </Button>
        )}
      </div>

      <div className={`px-4 py-3 border-t border-line flex gap-2 ${isLarge ? 'items-end' : 'items-center'}`}>
        {isLarge
          ? <textarea {...box} ref={boxRef} rows={3} className="field min-w-0 flex-1 resize-none text-sm" />
          : <input {...box} className="flex-1 field text-sm" />}
        {running ? (
          <Button size="sm" variant="danger" onClick={firstPress(chat.stopRun)} disabled={chat.stopping}>
            {chat.stopping ? 'Stopping...' : 'Stop'}
          </Button>
        ) : (
          <Button size="sm" onClick={onSend} disabled={!input.trim() || isOff}>
            <Send size={12} />
            {sendLabel}
          </Button>
        )}
      </div>
    </div>
  );
}
