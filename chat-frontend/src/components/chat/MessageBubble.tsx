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
    ? 'bg-spotify-green'
    : isInterrupt
      ? 'bg-amber-500'
      : isSystem
        ? 'bg-spotify-yellow'
        : 'bg-spotify-gray border border-spotify-line';

  const bubbleBg = isUser
    ? 'bg-spotify-green text-white rounded-br-md'
    : isInterrupt
      ? 'bg-amber-50 border border-amber-300 text-amber-900 rounded-bl-md'
      : isSystem
        ? 'bg-spotify-yellow/10 border border-spotify-yellow/30 text-spotify-white rounded-bl-md'
        : 'bg-spotify-darkgray text-spotify-white border border-spotify-gray rounded-bl-md';

  return (
    <div className={`flex gap-3 ${isUser ? 'flex-row-reverse' : 'flex-row'}`}>
      <div
        className={`shrink-0 w-8 h-8 rounded-full flex items-center justify-center ${iconBg}`}
      >
        {isUser ? (
          <User size={16} className="text-white" />
        ) : isInterrupt ? (
          <ShieldAlert size={16} className="text-white" />
        ) : isSystem ? (
          <AlertCircle size={16} className="text-white" />
        ) : (
          <Bot size={16} className="text-spotify-silver" />
        )}
      </div>

      <div className={`min-w-0 max-w-[85%] md:max-w-[70%] rounded-2xl px-4 py-3 ${bubbleBg}`}>
        {message.attachments && message.attachments.length > 0 && (
          <MessageAttachments attachments={message.attachments} />
        )}

        {isInterrupt && message.interruptNode && (
          <p className="mb-1 text-[10px] font-medium uppercase tracking-wider opacity-60">
            {message.interruptNode}
          </p>
        )}

        {useMarkdown ? (
          <MarkdownContent text={message.content} untrusted={isInterrupt} />
        ) : isUser && !message.content.trim() ? null : (
          <p className="text-sm whitespace-pre-wrap break-words">{message.content}</p>
        )}

        {isInterrupt && message.interruptContent && (
          <div className="mt-3 pt-3 border-t border-amber-300">
            <p className="mb-1 text-[10px] font-medium uppercase tracking-wider text-amber-700/60">
              Content for review
            </p>
            <MarkdownContent untrusted text={message.interruptContent} className="text-spotify-white" />
          </div>
        )}

        {message.closedReason && (
          <p className="mt-2 text-xs font-medium break-words">{message.closedReason}</p>
        )}

        {message.workflowName && !isUser && (
          <p className="mt-1.5 text-[10px] opacity-60">
            via {message.workflowName}
          </p>
        )}

        {message.runSummary && (
          <p className="mt-1.5 text-xs text-spotify-lightgray break-words">{message.runSummary}</p>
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
          className={`mt-1 text-[10px] ${
            isUser ? 'text-white/50' : 'text-spotify-lightgray'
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
