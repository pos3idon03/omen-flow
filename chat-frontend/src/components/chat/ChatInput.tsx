import { useState, useRef, useCallback, KeyboardEvent, useEffect, useId } from 'react';
import { Send, Square, Loader2, Paperclip, X, Check, AlertCircle } from 'lucide-react';
import { useChatStore } from '../../stores/chatStore';
import { isRunningHere } from '../../stores/runTurn';
import AttachmentBar, { TYPE_ICONS } from '../shared/AttachmentBar';
import VoiceRecorder from '../shared/VoiceRecorder';
import { uploadAttachment } from '../../api/chat';
import { isAboutTool } from '../../utils/actionReview';
import type { ChatMessage } from '../../types/chat';
import type { Attachment } from '../../types/execution';
import { classifyFile } from '../../utils/attachmentDisplay';
import { isRefused } from '../../utils/failedRequest';
import { firstPress } from '../../utils/firstPress';
import { useKeptText } from '../../hooks/useKeptText';

type UploadStatus = 'uploading' | 'uploaded' | 'error';

interface PendingFile {
  file: File;
  status: UploadStatus;
  attachment?: Attachment;
  error?: Error;
  abortController?: AbortController;
}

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
  const [pendingFiles, setPendingFiles] = useState<PendingFile[]>([]);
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

  const hasAttachments = pendingFiles.length > 0;
  const failedCount = pendingFiles.filter((p) => p.status === 'error').length;
  const anyUploading = pendingFiles.some((p) => p.status === 'uploading');
  const hasContent = text.trim().length > 0 || pendingFiles.some((p) => p.status !== 'error');
  const busy = running || starting || disabled || onlyButtons;
  // A message never goes without a file that the person attached to it.
  const canSend = hasContent && !busy && !anyUploading && failedCount === 0;

  const uploadFile = useCallback(async (file: File) => {
    try {
      const res = await uploadAttachment(file);
      setPendingFiles((prev) =>
        prev.map((p) => (p.file === file ? { ...p, status: 'uploaded' as const, attachment: res.attachment } : p)),
      );
    } catch (err) {
      setPendingFiles((prev) =>
        prev.map((p) => (p.file === file ? { ...p, status: 'error' as const, error: err as Error } : p)),
      );
    }
  }, []);

  const handleAddFiles = useCallback(
    (newFiles: File[]) => {
      const entries: PendingFile[] = newFiles.map((f) => ({
        file: f,
        status: 'uploading' as const,
      }));
      setPendingFiles((prev) => [...prev, ...entries]);
      newFiles.forEach(uploadFile);
    },
    [uploadFile],
  );

  const handleRetry = (file: File) => {
    setPendingFiles((prev) => prev.map((p) => (p.file === file ? { file, status: 'uploading' } : p)));
    void uploadFile(file);
  };

  // What the server did not take can be sent again, or not.
  useEffect(() => {
    if (newThreadAgentId || !returned || returned.conversationId !== activeId) return;
    setText((prev) => prev || returned.text);
    setPendingFiles((prev) => (prev.length > 0 ? prev : returned.attachments.map((attachment) => ({
      file: new File([], attachment.original_name, { type: attachment.mime_type }), status: 'uploaded', attachment,
    }))));
    takeReturned();
  }, [returned, activeId, takeReturned, newThreadAgentId]);

  const handleRemoveFile = useCallback((index: number) => {
    setPendingFiles((prev) => prev.filter((_, i) => i !== index));
  }, []);

  const handleVoiceRecorded = useCallback(
    (file: File) => {
      handleAddFiles([file]);
    },
    [handleAddFiles],
  );

  const handleSend = useCallback(() => {
    if (!canSend) return;
    const trimmed = text.trim();

    const uploadedAttachments = pendingFiles
      .filter((p) => p.status === 'uploaded' && p.attachment)
      .map((p) => p.attachment!);

    const options = { preUploadedAttachments: uploadedAttachments.length > 0 ? uploadedAttachments : undefined };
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
  }, [canSend, text, pendingFiles, sendMessage, newThreadAgentId]);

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
        {hasAttachments && (
          <div className="mb-3 flat:mb-0 flat:w-full space-y-2">
            <div className="flex flex-wrap gap-2 max-h-[30dvh] overflow-y-auto">
              {pendingFiles.map((pending, idx) => {
                const kind = classifyFile(pending.file);
                const Icon = TYPE_ICONS[kind] || Paperclip;
                if (pending.status === 'error') {
                  const button = `shrink-0 min-h-[32px] min-w-[32px] flex items-center justify-center
                    rounded-full hover:text-spotify-white focus:outline-none focus-visible:ring-2 focus-visible:ring-spotify-green`;
                  return (
                    <div
                      key={`${pending.file.name}-${idx}`}
                      className="flex w-full items-center gap-2 rounded-xl border border-red-500/20 bg-red-500/10 pl-3 pr-1 py-1
                        text-xs text-spotify-silver"
                    >
                      <AlertCircle size={14} className="shrink-0 text-spotify-red" aria-hidden />
                      <p role="alert" className="min-w-0 flex-1 py-1 [overflow-wrap:anywhere]">
                        <span className="font-medium text-spotify-red">{pending.file.name} was not attached.</span>{' '}
                        {pending.error?.message}
                      </p>
                      {!isRefused(pending.error) && (
                        <button
                          type="button"
                          aria-label={`Try again: ${pending.file.name}`}
                          onClick={() => handleRetry(pending.file)}
                          className={`${button} px-2 font-medium underline`}
                        >
                          Try again
                        </button>
                      )}
                      <button
                        type="button"
                        aria-label={`Remove ${pending.file.name}`}
                        onClick={() => handleRemoveFile(idx)}
                        className={button}
                      >
                        <X size={14} />
                      </button>
                    </div>
                  );
                }
                return (
                  <div
                    key={`${pending.file.name}-${idx}`}
                    className="flex items-center gap-1.5 rounded-full px-3 py-1 text-xs max-w-[200px] bg-spotify-gray text-spotify-silver"
                  >
                    <Icon size={12} className="shrink-0" />
                    <span className="truncate">{pending.file.name}</span>
                    {pending.status === 'uploading'
                      ? <Loader2 size={10} className="animate-spin text-spotify-green shrink-0" />
                      : <Check size={10} className="text-spotify-green shrink-0" />}
                    <button
                      type="button"
                      aria-label={`Remove ${pending.file.name}`}
                      onClick={(e) => {
                        e.stopPropagation();
                        handleRemoveFile(idx);
                      }}
                      className="ml-auto flex shrink-0 items-center justify-center rounded-full hover:text-spotify-white transition-colors
                        focus:outline-none focus-visible:ring-2 focus-visible:ring-spotify-green"
                    >
                      <X size={12} />
                    </button>
                  </div>
                );
              })}
            </div>
            {failedCount > 0 && (
              <p id={heldId} className="px-1 text-xs text-spotify-silver">
                To send your message, remove the {failedCount > 1 ? 'files that were' : 'file that was'} not attached.
              </p>
            )}
          </div>
        )}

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
              onAdd={handleAddFiles}
              onRemove={handleRemoveFile}
              disabled={busy}
              hideFiles
            />
          </div>

          <div className="flex items-center gap-1">
            <VoiceRecorder onRecorded={handleVoiceRecorded} disabled={busy} />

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
                  transition-opacity duration-200"
              >
                {anyUploading || starting ? (
                  <Loader2 size={16} className="animate-spin" />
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
