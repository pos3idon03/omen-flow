import { User, Bot, AlertCircle, ShieldAlert } from 'lucide-react';
import type { ChatMessage } from '../../types/chat';
import { useChatStore } from '../../stores/chatStore';
import MarkdownContent from '../shared/MarkdownContent';
import MessageAttachments from '../shared/MessageAttachments';
import MessageExportMenu from '../shared/MessageExportMenu';
import TrustPanel from './trust/TrustPanel';

interface MessageBubbleProps {
  message: ChatMessage;
}

export default function MessageBubble({ message }: MessageBubbleProps) {
  const evaluation = useChatStore((s) => s.evaluations[message.id]);
  const isUser = message.role === 'user';
  const isSystem = message.role === 'system';
  const isInterrupt = message.role === 'interrupt';
  const isAssistant = message.role === 'assistant';
  const useMarkdown = isAssistant || isInterrupt;

  const iconBg = isUser
    ? 'bg-accent-soft text-accent-ink'
    : isInterrupt || isSystem
      ? 'bg-warning-soft text-warning'
        : 'bg-surface-sunken border border-line';

  const bubbleBg = isUser
    ? 'bg-accent-soft text-ink rounded-br-sm'
    : isInterrupt
      ? 'bg-warning-soft border border-warning/40 text-ink rounded-bl-sm'
      : isSystem
        ? 'bg-warning-soft border border-warning/40 text-ink rounded-bl-sm'
        : 'bg-surface text-ink border border-line rounded-bl-sm';

  return (
    <div className={`flex gap-3 ${isUser ? 'flex-row-reverse' : 'flex-row'}`}>
      <div
        className={`shrink-0 w-8 h-8 rounded-full flex items-center justify-center ${iconBg}`}
      >
        {isUser ? (
          <User size={16} aria-hidden />
        ) : isInterrupt ? (
          <ShieldAlert size={16} aria-hidden />
        ) : isSystem ? (
          <AlertCircle size={16} aria-hidden />
        ) : (
          <Bot size={16} className="text-ink-muted" />
        )}
      </div>

      <div className={`min-w-0 max-w-[85%] md:max-w-[70%] rounded-lg px-4 py-3 ${bubbleBg}`}>
        {message.attachments && message.attachments.length > 0 && (
          <MessageAttachments attachments={message.attachments} />
        )}

        {isInterrupt && message.interruptNode && (
          <p className="mb-1 text-xs font-medium text-ink-muted">
            {message.interruptNode}
          </p>
        )}

        {useMarkdown ? (
          <MarkdownContent text={message.content} untrusted={isInterrupt} />
        ) : isUser && !message.content.trim() ? null : (
          <p className="text-sm whitespace-pre-wrap break-words">{message.content}</p>
        )}

        {isInterrupt && message.interruptContent && (
          <div className="mt-3 pt-3 border-t border-warning/40">
            <p className="mb-1 text-xs font-medium text-warning">
              Content for review
            </p>
            <MarkdownContent untrusted text={message.interruptContent} className="text-ink" />
          </div>
        )}

        {message.closedReason && (
          <p className="mt-2 text-xs font-medium break-words">{message.closedReason}</p>
        )}

        {message.workflowName && !isUser && (
          <p className="mt-1.5 text-xs text-ink-muted">
            via {message.workflowName}
          </p>
        )}

        {message.runSummary && (
          <p className="mt-1.5 text-xs text-ink-subtle break-words">{message.runSummary}</p>
        )}

        {isAssistant && evaluation && (
          <TrustPanel evaluation={evaluation} />
        )}

        {(isAssistant || isInterrupt) && message.content.trim() && (
          <div className="mt-1.5">
            <MessageExportMenu markdown={message.content} />
          </div>
        )}

        <p
          className={`mt-1 text-xs ${
            isUser ? 'text-ink-muted' : 'text-ink-subtle'
          }`}
        >
          {new Date(message.timestamp).toLocaleTimeString([], {
            hour: '2-digit',
            minute: '2-digit',
          })}
        </p>
      </div>
    </div>
  );
}
