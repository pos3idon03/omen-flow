import { useState, useRef, useCallback, KeyboardEvent, useEffect } from 'react';
import { Send, Square, Loader2, Paperclip, X, Check, AlertCircle } from 'lucide-react';
import { useChatStore } from '../../stores/chatStore';
import { isRunningHere } from '../../stores/runTurn';
import AttachmentBar, { classifyFile, TYPE_ICONS } from '../shared/AttachmentBar';
import VoiceRecorder from '../shared/VoiceRecorder';
import { uploadAttachment } from '../../api/chat';
import { isAboutTool } from '../../utils/actionReview';
import type { ChatMessage } from '../../types/chat';
import type { Attachment } from '../../types/execution';

type UploadStatus = 'uploading' | 'uploaded' | 'error';

interface PendingFile {
  file: File;
  status: UploadStatus;
  attachment?: Attachment;
  abortController?: AbortController;
}

interface ChatInputProps {
  disabled?: boolean;
  /** The question that is open, which a text answers unless only buttons do. */
  question?: ChatMessage | null;
}

export default function ChatInput({ disabled = false, question }: ChatInputProps) {
  const [text, setText] = useState('');
  const [pendingFiles, setPendingFiles] = useState<PendingFile[]>([]);
  const textareaRef = useRef<HTMLTextAreaElement>(null);

  const running = useChatStore(isRunningHere);
  const stopping = useChatStore((s) => !!s.activeConversationId && s.stopping.has(s.activeConversationId));
  const sendMessage = useChatStore((s) => s.sendMessage);
  const stopExecution = useChatStore((s) => s.stopExecution);
  const activeId = useChatStore((s) => s.activeConversationId);
  const returned = useChatStore((s) => s.returned);
  const takeReturned = useChatStore((s) => s.takeReturned);
  const onlyButtons = !!question && isAboutTool(question.question?.metadata);

  const hasAttachments = pendingFiles.length > 0;
  const allUploaded = pendingFiles.every((p) => p.status === 'uploaded');
  const anyUploading = pendingFiles.some((p) => p.status === 'uploading');
  const hasContent = text.trim().length > 0 || hasAttachments;
  const busy = running || disabled || onlyButtons;
  const canSend = hasContent && !busy && !anyUploading;

  const uploadFile = useCallback(async (file: File, index: number) => {
    try {
      const res = await uploadAttachment(file);
      setPendingFiles((prev) =>
        prev.map((p, i) =>
          i === index ? { ...p, status: 'uploaded' as const, attachment: res.attachment } : p,
        ),
      );
    } catch {
      setPendingFiles((prev) =>
        prev.map((p, i) => (i === index ? { ...p, status: 'error' as const } : p)),
      );
    }
  }, []);

  const handleAddFiles = useCallback(
    (newFiles: File[]) => {
      const startIdx = pendingFiles.length;
      const entries: PendingFile[] = newFiles.map((f) => ({
        file: f,
        status: 'uploading' as const,
      }));
      setPendingFiles((prev) => [...prev, ...entries]);
      newFiles.forEach((file, i) => uploadFile(file, startIdx + i));
    },
    [pendingFiles.length, uploadFile],
  );

  // What the server did not take can be sent again, or not.
  useEffect(() => {
    if (!returned || returned.conversationId !== activeId) return;
    setText((prev) => prev || returned.text);
    setPendingFiles((prev) => (prev.length > 0 ? prev : returned.attachments.map((attachment) => ({
      file: new File([], attachment.original_name, { type: attachment.mime_type }), status: 'uploaded', attachment,
    }))));
    takeReturned();
  }, [returned, activeId, takeReturned]);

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
    if (!trimmed && pendingFiles.length === 0) return;

    const uploadedAttachments = pendingFiles
      .filter((p) => p.status === 'uploaded' && p.attachment)
      .map((p) => p.attachment!);

    sendMessage(trimmed, undefined, {
      preUploadedAttachments: uploadedAttachments.length > 0 ? uploadedAttachments : undefined,
    });
    setText('');
    setPendingFiles([]);

    setTimeout(() => textareaRef.current?.focus(), 0);
  }, [canSend, text, pendingFiles, sendMessage]);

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

  let placeholder = 'Type a message...';
  if (disabled) placeholder = 'Select a job position to start chatting...';
  else if (onlyButtons) placeholder = 'A question is waiting for an answer...';
  else if (question) placeholder = 'Type your answer...';

  const StatusIcon = ({ status }: { status: UploadStatus }) => {
    if (status === 'uploading') return <Loader2 size={10} className="animate-spin text-spotify-green shrink-0" />;
    if (status === 'uploaded') return <Check size={10} className="text-spotify-green shrink-0" />;
    return <AlertCircle size={10} className="text-spotify-red shrink-0" />;
  };

  return (
    <div className="px-4 pb-4 pt-2 low:pb-2 bg-spotify-black">
      <div className="rounded-2xl border border-spotify-gray bg-spotify-darkgray shadow-lg px-4 py-3 low:py-1
        flat:flex flat:flex-wrap flat:items-center flat:gap-3
        has-[textarea:focus-visible]:ring-2 has-[textarea:focus-visible]:ring-spotify-green">
        {hasAttachments && (
          <div className="mb-3 flat:mb-0 flat:w-full space-y-2">
            <div className="flex flex-wrap gap-2">
              {pendingFiles.map((pending, idx) => {
                const kind = classifyFile(pending.file);
                const Icon = TYPE_ICONS[kind] || Paperclip;
                return (
                  <div
                    key={`${pending.file.name}-${idx}`}
                    className={`flex items-center gap-1.5 rounded-full px-3 py-1
                      text-xs max-w-[200px] ${
                        pending.status === 'error'
                          ? 'bg-red-500/10 text-red-400 border border-red-500/20'
                          : 'bg-spotify-gray text-spotify-silver'
                      }`}
                  >
                    <Icon size={12} className="shrink-0" />
                    <span className="truncate">{pending.file.name}</span>
                    <StatusIcon status={pending.status} />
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
                onClick={stopExecution}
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
                aria-label="Send"
                onClick={handleSend}
                disabled={!canSend}
                className="shrink-0 w-11 h-11 md:w-9 md:h-9 flex items-center justify-center rounded-full
                  bg-spotify-green text-white
                  hover:bg-spotify-green-light active:scale-95
                  disabled:opacity-50 disabled:pointer-events-none
                  transition-opacity duration-200"
              >
                {anyUploading ? (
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
