import { useEffect, useState, useRef, useId, type KeyboardEvent } from 'react';
import { Send, Sparkles, Loader2 } from 'lucide-react';
import { useDeepAgentStore } from '../../stores/deepAgentStore';
import { useKeptText } from '../../hooks/useKeptText';
import { toPending, usePendingFiles } from '../../hooks/usePendingFiles';
import AttachmentBar from '../shared/AttachmentBar';
import PendingFiles from '../shared/PendingFiles';
import VoiceRecorder from '../shared/VoiceRecorder';

interface DeepAgentInputProps {
  /** A follow-up inside an open plan, which needs no introduction. */
  followUp?: boolean;
}

/** What a message of files alone asks, for example a voice note. */
const FILES_ONLY = 'Do what the attached files ask.';

const FOLLOW_UP_PLACEHOLDERS: Record<string, string> = {
  awaiting_clarification: 'Answer the questions above to continue...',
  awaiting_step_clarification: 'Provide the requested information to continue execution...',
};

export default function DeepAgentInput({ followUp = false }: DeepAgentInputProps) {
  const [text, setText] = useState('');
  useKeptText(text, setText);
  const { pendingFiles, setPendingFiles, addFiles, retryFile, removeFile, failedCount, anyUploading, hasFiles, attachments } =
    usePendingFiles();
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const heldId = useId();
  const running = useDeepAgentStore((s) => s.running);
  const planStatus = useDeepAgentStore((s) => s.planStatus);
  const sendMessage = useDeepAgentStore((s) => s.sendMessage);
  // Such an answer goes to the step that asked, which takes no files.
  const takesFiles = planStatus !== 'awaiting_step_clarification';
  const [dropped, setDropped] = useState(false);
  if (!takesFiles && pendingFiles.length > 0) {
    setPendingFiles([]);
    setDropped(true);
  } else if (takesFiles && dropped) {
    setDropped(false);
  }

  const returned = useDeepAgentStore((s) => s.returned);
  const takeReturned = useDeepAgentStore((s) => s.takeReturned);
  // What the server did not take can be sent again, or not.
  useEffect(() => {
    if (!returned) return;
    setText((now) => now || returned.text);
    setPendingFiles((now) => (now.length > 0 ? now : toPending(returned.attachments)));
    takeReturned();
  }, [returned, takeReturned, setPendingFiles]);

  const hasContent = text.trim().length > 0 || hasFiles;
  // A message never goes without a file that the person attached to it.
  const canSend = hasContent && !running && !anyUploading && failedCount === 0;
  const described = failedCount > 0 ? heldId : undefined;

  const handleSend = () => {
    if (!canSend) return;
    sendMessage(text.trim() || FILES_ONLY, { attachments });
    setText('');
    setPendingFiles([]);
    setTimeout(() => textareaRef.current?.focus(), 0);
  };

  const handleKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      handleSend();
    }
  };

  const handleInput = () => {
    const el = textareaRef.current;
    if (!el) return;
    el.style.height = 'auto';
    el.style.height = `${Math.min(el.scrollHeight, 120)}px`;
  };

  return (
    <div className="w-full max-w-2xl mx-auto">
      {!followUp && (
        <div className="flex items-center gap-2 mb-2 px-1">
          <Sparkles size={14} className="text-accent-ink" aria-hidden />
          <span className="text-xs text-ink-muted">
            Complex tasks — plans and runs several agents for multi-step work
          </span>
        </div>
      )}
      <div className="rounded-lg border border-line-strong bg-surface shadow-card px-4 py-3
        transition-colors has-[textarea:focus-visible]:border-focus has-[textarea:focus-visible]:ring-1 has-[textarea:focus-visible]:ring-focus">
        <PendingFiles files={pendingFiles} onRetry={retryFile} onRemove={removeFile} heldId={heldId} />
        {/* Always there: a screen reader reads out only a change of a live region it already knows. */}
        <p role="status" className={`px-1 text-xs text-ink-muted ${dropped ? 'pb-1' : ''}`}>
          {dropped && 'This step takes a written answer, so the attached files were removed.'}
        </p>
        <textarea
          ref={textareaRef}
          value={text}
          onChange={(e) => setText(e.target.value)}
          onInput={handleInput}
          onKeyDown={handleKeyDown}
          placeholder={followUp
            ? FOLLOW_UP_PLACEHOLDERS[planStatus] ?? 'Ask a follow-up or start a new task...'
            : "Ask anything — I'll plan and execute across your agents..."}
          aria-label="Message"
          aria-describedby={described}
          rows={1}
          disabled={running}
          className="w-full resize-none min-h-[40px] max-h-[120px] py-2 px-1
            bg-transparent text-ink placeholder-ink-subtle
            focus:outline-none text-sm"
        />
        <div className="flex items-center justify-between gap-1 pt-1">
          <div className="flex items-center gap-1">
            {takesFiles && (
              <AttachmentBar
                files={pendingFiles.map((p) => p.file)}
                onAdd={addFiles}
                onRemove={removeFile}
                disabled={running}
                hideFiles
              />
            )}
          </div>
          <div className="flex items-center gap-1">
            {takesFiles && <VoiceRecorder onRecorded={(file) => addFiles([file])} disabled={running} />}
            {hasContent && (
              <button
                type="button"
                aria-label="Send"
                onClick={handleSend}
                disabled={!canSend}
                aria-describedby={described}
                className="btn btn-primary h-11 w-11 shrink-0 p-0 md:h-9 md:w-9"
              >
                {running || anyUploading ? (
                  <Loader2 size={16} className="animate-spin motion-reduce:animate-none" aria-hidden />
                ) : (
                  <Send size={16} aria-hidden />
                )}
              </button>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
