import { useState, useRef, useCallback, KeyboardEvent, useEffect, useId } from 'react';
import { Send, Square, Loader2 } from 'lucide-react';
import { useChatStore } from '../../stores/chatStore';
import { isRunningHere } from '../../stores/runTurn';
import AttachmentBar from '../shared/AttachmentBar';
import PendingFiles from '../shared/PendingFiles';
import VoiceRecorder from '../shared/VoiceRecorder';
import { isAboutTool } from '../../utils/actionReview';
import type { ChatMessage } from '../../types/chat';
import { firstPress } from '../../utils/firstPress';
import { useKeptText } from '../../hooks/useKeptText';
import { toPending, usePendingFiles } from '../../hooks/usePendingFiles';

interface ChatInputProps {
  disabled?: boolean;
  /** The question that is open, which a text answers unless only buttons do. */
  question?: ChatMessage | null;
  /** Each message begins a new thread with this agent. The conversation that is open in the store has no part in it. */
  newThreadAgentId?: string;
  autoFocus?: boolean;
}

export default function ChatInput({ disabled = false, question, newThreadAgentId, autoFocus }: ChatInputProps) {
  const [text, setText] = useState('');
  useKeptText(text, setText);
  const { pendingFiles, setPendingFiles, addFiles, retryFile, removeFile, failedCount, anyUploading, hasFiles, attachments } =
    usePendingFiles();
  /** A new thread is being made. */
  const [starting, setStarting] = useState(false);
  const [failure, setFailure] = useState('');
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const heldId = useId();

  const isRunShown = useChatStore(isRunningHere);
  const running = isRunShown && !newThreadAgentId;
  const stopping = useChatStore((s) => !!s.activeConversationId && s.stopping.has(s.activeConversationId));
  const sendMessage = useChatStore((s) => s.sendMessage);
  const stopExecution = useChatStore((s) => s.stopExecution);
  const activeId = useChatStore((s) => s.activeConversationId);
  const returned = useChatStore((s) => s.returned);
  const takeReturned = useChatStore((s) => s.takeReturned);
  const onlyButtons = !!question && isAboutTool(question.question?.metadata);

  const hasContent = text.trim().length > 0 || hasFiles;
  const busy = running || starting || disabled || onlyButtons;
  // A message never goes without a file that the person attached to it.
  const canSend = hasContent && !busy && !anyUploading && failedCount === 0;

  // What the server did not take can be sent again, or not.
  useEffect(() => {
    if (newThreadAgentId || !returned || returned.conversationId !== activeId) return;
    setText((prev) => prev || returned.text);
    setPendingFiles((prev) => (prev.length > 0 ? prev : toPending(returned.attachments)));
    takeReturned();
  }, [returned, activeId, takeReturned, newThreadAgentId, setPendingFiles]);

  const handleSend = useCallback(() => {
    if (!canSend) return;
    const trimmed = text.trim();

    const options = { preUploadedAttachments: attachments.length > 0 ? attachments : undefined };
    const focus = () => setTimeout(() => textareaRef.current?.focus(), 0);

    if (newThreadAgentId) {
      // Nothing is cleared: the new thread takes the place of this box, and without one all is still here.
      setStarting(true);
      setFailure('');
      sendMessage(trimmed, undefined, { ...options, newThreadAgentId })
        .catch((err: Error) => {
          setFailure(err.message);
          focus();
        })
        .finally(() => setStarting(false));
      return;
    }

    sendMessage(trimmed, undefined, options);
    setText('');
    setPendingFiles([]);
    focus();
  }, [canSend, text, attachments, sendMessage, newThreadAgentId, setPendingFiles]);

  const handleKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      handleSend();
    }
  };

  const handleTextareaInput = () => {
    const el = textareaRef.current;
    if (!el) return;
    el.style.height = 'auto';
    el.style.height = `${Math.min(el.scrollHeight, 160)}px`;
  };

  let placeholder = newThreadAgentId ? 'Ask anything, or attach a file...' : 'Type a message...';
  if (disabled) placeholder = 'Select a job position to start chatting...';
  else if (onlyButtons) placeholder = 'A question is waiting for an answer...';
  else if (question) placeholder = 'Type your answer...';

  return (
    <div className="px-4 pb-4 pt-2 low:pb-2 bg-spotify-black">
      {failure && (
        <p role="alert" className="px-1 pb-2 text-sm text-spotify-red break-words">
          This was not sent. {failure} Your message is still here, so you can try again.
        </p>
      )}
      <div className="rounded-2xl border border-spotify-gray bg-spotify-darkgray shadow-lg px-4 py-3 low:py-1
        flat:flex flat:flex-wrap flat:items-center flat:gap-3
        has-[textarea:focus-visible]:ring-2 has-[textarea:focus-visible]:ring-spotify-green">
        <PendingFiles files={pendingFiles} onRetry={retryFile} onRemove={removeFile} heldId={heldId} />

        <textarea
          ref={textareaRef}
          value={text}
          onChange={(e) => setText(e.target.value)}
          onInput={handleTextareaInput}
          onKeyDown={handleKeyDown}
          placeholder={placeholder}
          aria-label="Message"
          aria-describedby={failedCount > 0 ? heldId : undefined}
          autoFocus={autoFocus}
          rows={1}
          disabled={busy}
          className="w-full flat:w-0 flat:flex-1 resize-none min-h-[40px] max-h-[min(160px,25dvh)] py-2 px-1
            bg-transparent text-spotify-white placeholder-spotify-lightgray
            focus:outline-none text-sm"
        />

        <div className="flex items-center justify-between gap-1 pt-1 flat:pt-0">
          <div className="flex items-center gap-1">
            <AttachmentBar
              files={pendingFiles.map((p) => p.file)}
              onAdd={addFiles}
              onRemove={removeFile}
              disabled={busy}
              hideFiles
            />
          </div>

          <div className="flex items-center gap-1">
            <VoiceRecorder onRecorded={(file) => addFiles([file])} disabled={busy} />

            {running ? (
              <button
                type="button"
                onClick={firstPress(stopExecution)}
                disabled={stopping}
                className="shrink-0 min-w-[44px] h-11 md:min-w-[36px] md:h-9 px-3 flex items-center justify-center gap-1.5
                  rounded-full bg-spotify-red text-white text-sm font-medium hover:brightness-110
                  active:scale-95 disabled:opacity-60 disabled:pointer-events-none transition-all duration-150
                  focus:outline-none focus-visible:ring-2 focus-visible:ring-spotify-green focus-visible:ring-offset-2"
              >
                <Square size={14} aria-hidden /> {stopping ? 'Stopping...' : 'Stop'}
              </button>
            ) : (hasContent && (
              <button
                type="button"
                aria-label={starting ? 'Sending' : 'Send'}
                onClick={handleSend}
                disabled={!canSend}
                aria-describedby={failedCount > 0 ? heldId : undefined}
                className="shrink-0 w-11 h-11 md:w-9 md:h-9 flex items-center justify-center rounded-full
                  bg-spotify-green text-white
                  hover:bg-spotify-green-light active:scale-95
                  disabled:opacity-50 disabled:pointer-events-none
                  transition-opacity duration-200
                  focus:outline-none focus-visible:ring-2 focus-visible:ring-spotify-green focus-visible:ring-offset-2"
              >
                {anyUploading || starting ? (
                  <Loader2 size={16} className="animate-spin motion-reduce:animate-none" />
                ) : (
                  <Send size={16} />
                )}
              </button>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}
