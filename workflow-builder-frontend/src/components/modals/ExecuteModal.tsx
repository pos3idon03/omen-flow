import { useState, useRef, useEffect, useCallback, useId } from 'react';
import Modal from '../shared/Modal';
import Input from '../shared/Input';
import Button from '../shared/Button';
import AttachmentBar from '../shared/AttachmentBar';
import VoiceRecorder from '../shared/VoiceRecorder';
import { terminateThread, uploadAttachment } from '../../api/execution';
import ActionArguments, { VisibleText } from '../shared/ActionArguments';
import ActionReview, { ActionReviewCard } from '../shared/ActionReview';
import WaitingForReviewer from '../shared/WaitingForReviewer';
import { waitForReviewer, type ReviewState } from '../../api/waitForReviewer';
import { useFocusAfterQuestion } from '../../hooks/useFocusAfterQuestion';
import { useStop } from '../../hooks/useStop';
import { followRun, resumeRun, startRun, terminateRun, type RunEvent, type StartRunResponse } from '../../api/runs';
import { isConversationGone, isLost, LOST_REQUEST } from '../../utils/failedRequest';
import {
  afterRefusal, ANSWERED_LONG_AGO, isLastEvent, keptText, LEFT_QUESTION, questionOf, type Question,
} from '../../utils/runQuestions';
import { isAboutTool, type ToolQuestion } from '../../utils/actionReview';
import type { ApprovalDecision } from '../../types/approval';
import type { Attachment } from '../../types/execution';
import { Play, Square, Loader2, Check, AlertCircle } from 'lucide-react';
import { firstPress } from '../../utils/firstPress';

interface ExecuteModalProps {
  open: boolean;
  onClose: () => void;
  workflowId: string;
}

interface StreamChunk extends ToolQuestion {
  type: string;
  node?: string;
  name?: string;
  content?: string;
  /** Of 'doc_progress' and 'doc_done'. */
  filename?: string;
  response?: string;
  thread_id?: string;
  message?: string;
  /** Set here: the run only waited, so it was its question that ended. */
  closed?: boolean;
}

function QuestionText({ text }: { text: string }) {
  if (!text) return null;
  return (
    <p className="text-sm text-spotify-white whitespace-pre-wrap break-words max-h-40 overflow-y-auto">
      <VisibleText text={text} />
    </p>
  );
}

type UploadStatus = 'uploading' | 'uploaded' | 'error';

interface PendingFile {
  file: File;
  status: UploadStatus;
  attachment?: Attachment;
  error?: Error;
}

export default function ExecuteModal({ open, onClose, workflowId }: ExecuteModalProps) {
  const [message, setMessage] = useState('');
  const [threadId, setThreadId] = useState('');
  const [running, setRunning] = useState(false);
  const [pendingFiles, setPendingFiles] = useState<PendingFile[]>([]);
  const [chunks, setChunks] = useState<StreamChunk[]>([]);
  const [finalResponse, setFinalResponse] = useState('');
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [question, setQuestion] = useState<Question | null>(null);
  const controllerRef = useRef<AbortController | null>(null);
  const outputRef = useRef<HTMLDivElement>(null);
  const boxRef = useRef<HTMLDivElement>(null);
  const heldId = useId();
  const runIdRef = useRef<string | null>(null);
  /** The run that is being started, and whether to stop it at once. */
  const startRef = useRef<{ stop: boolean } | null>(null);
  const waiting = question?.forReviewer ?? false;
  const waitingRef = useRef(waiting);
  waitingRef.current = waiting;

  const { stopping, begin, stop, settle, reset } = useStop({
    isWaiting: () => waitingRef.current,
    onStopped: () => {
      // A run that only waits has no stream of its own to say it.
      clearQuestion();
      setChunks((prev) => [...prev, { type: 'terminated' }]);
    },
    onLeave: (reason) => {
      clearQuestion();
      setError(reason);
    },
    onMessage: (text, failed) => (failed ? setError(text) : setNotice(text)),
  });
  /** A tool is approved with buttons: a typed "yes" could approve what was not shown in full. */
  const deciding = !waiting && isAboutTool(question?.metadata);
  useFocusAfterQuestion(waiting || deciding, running, boxRef);

  const clearQuestion = () => {
    controllerRef.current?.abort();
    reset();
    setQuestion(null);
    setNotice('');
  };

  const leaveQuestion = () => {
    clearQuestion();
    // The old conversation still waits for the answer, or went on where nobody can see it.
    setThreadId('');
    setNotice(`${question?.state === 'expired' ? ANSWERED_LONG_AGO : LEFT_QUESTION} The next Run starts a new conversation.`);
  };

  const anyUploading = pendingFiles.some((p) => p.status === 'uploading');
  const failedCount = pendingFiles.filter((p) => p.status === 'error').length;
  // Nothing runs without a file that the person attached to it.
  const canRun = (!!message.trim() || pendingFiles.length > 0) && !anyUploading && failedCount === 0;

  useEffect(() => {
    if (outputRef.current) {
      outputRef.current.scrollTop = outputRef.current.scrollHeight;
    }
  }, [chunks]);

  // Nothing is left to stop once a run has ended.
  useEffect(() => {
    if (!running) settle();
  }, [running, settle]);

  useEffect(() => {
    if (!open) {
      controllerRef.current?.abort();
      controllerRef.current = null;
    }
  }, [open]);

  useEffect(() => () => controllerRef.current?.abort(), []);

  const uploadFile = useCallback(
    async (file: File) => {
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
    },
    [],
  );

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

  const handleRemoveFile = useCallback((index: number) => {
    setPendingFiles((prev) => prev.filter((_, i) => i !== index));
  }, []);

  const handleVoiceRecorded = useCallback(
    (file: File) => {
      handleAddFiles([file]);
    },
    [handleAddFiles],
  );

  const show = (next: Question | null) => {
    setQuestion(next);
    if (next?.forReviewer && next.runId) follow(next.runId, true);
  };

  /** `answered` is the question whose answer was refused. */
  const refuse = (reason: unknown, answered: Question | null) => {
    runIdRef.current = null;
    setMessage((prev) => keptText(prev, reason));
    show(afterRefusal(answered, reason));
  };

  const follow = (runId: string, afterReview = false) => {
    controllerRef.current?.abort();
    runIdRef.current = runId;
    let onlyWaited = afterReview;
    const watch = {
      onEvent: (event: RunEvent) => {
        const e: StreamChunk = { ...event, closed: onlyWaited };
        onlyWaited = false;
        // A question can still be ended by a stop that was not answered yet.
        if (e.type === 'interrupt') settle();
        else if (isLastEvent(e.type)) reset();
        setQuestion(null);
        setNotice('');
        setRunning(!isLastEvent(e.type));
        if (e.type === 'thread_id' && e.thread_id) setThreadId(e.thread_id);
        if (e.type === 'done' && e.response) setFinalResponse(e.response);
        if (e.type === 'error') {
          setError(e.message || 'The run failed');
          refuse(e, null);
        }
        if (e.type === 'interrupt') {
          const asked = questionOf(e);
          show(asked);
          if (!asked.forReviewer) {
            // The box is for the answer now, and the files were already read.
            setMessage('');
            setPendingFiles([]);
          }
        }
        setChunks((prev) => [...prev, e]);
      },
      onError: (err: Error) => {
        clearQuestion();
        setError(err.message);
        setRunning(false);
      },
      onClosed: (message: string) => {
        clearQuestion();
        setChunks((prev) => [...prev, { type: 'terminated', message, closed: true }]);
      },
      onState: (state: ReviewState) => setQuestion((prev) => prev && { ...prev, state }),
    };
    controllerRef.current = afterReview
      ? waitForReviewer(runId, watch)
      : followRun(runId, watch.onEvent, watch.onError);
  };

  /** Starts a run, or answers the question of one, and shows what follows. */
  const begins = async (request: () => Promise<StartRunResponse>) => {
    const starting = { stop: false };
    startRef.current = starting;
    runIdRef.current = null;
    reset();
    setRunning(true);
    setError('');
    setNotice('');
    try {
      const run = await request();
      if (startRef.current !== starting) {
        // Closed in the meantime.
        if (starting.stop) terminateRun(run.run_id).catch(() => {});
        return;
      }
      setThreadId(run.thread_id);
      setQuestion(null);
      follow(run.run_id);
      if (starting.stop) handleStop();
    } catch (err) {
      if (startRef.current !== starting) return;
      setError(isLost(err) ? LOST_REQUEST : (err as Error).message || 'Failed to start run');
      const isGone = isConversationGone(err);
      refuse(err, isGone ? null : question);
      setRunning(false);
      if (!isGone) return;
      setThreadId('');
      setError(`${(err as Error).message} The next Run starts a new conversation.`);
    }
  };

  const handleRun = async () => {
    if (!canRun) return;
    const attachments = pendingFiles
      .filter((p) => p.status === 'uploaded' && p.attachment)
      .map((p) => p.attachment!);
    const files = attachments.length > 0 ? attachments : undefined;

    if (question) {
      await begins(() => resumeRun(workflowId, threadId, message.trim(), files, question.id));
      return;
    }
    setChunks([]);
    setFinalResponse('');
    await begins(() => startRun(workflowId, message.trim(), threadId || undefined, files));
  };

  /** The server reads the comment of a rejection after the colon. */
  const handleDecision = async (decision: ApprovalDecision, comment?: string) => {
    const answer = decision === 'rejected' && comment ? `rejected: ${comment}` : decision;
    await begins(() => resumeRun(workflowId, threadId, answer, undefined, question?.id));
  };

  const handleStop = () => {
    const runId = runIdRef.current;
    if (runId) {
      setError('');
      setNotice('');
      void stop(() => terminateRun(runId));
    } else if (waiting) {
      // After a refusal only the conversation is known, not the run that waits.
      setError('');
      setNotice('');
      void stop(() => terminateThread(threadId));
    } else if (startRef.current) {
      // It has no id yet: stopped as soon as it has one.
      startRef.current.stop = true;
      begin();
    }
  };

  const handleClose = () => {
    startRef.current = null;
    clearQuestion();
    setRunning(false);
    // Opened again, it is a new conversation: no text may answer a question that is not on the screen.
    setThreadId('');
    setChunks([]);
    setFinalResponse('');
    setError('');
    onClose();
  };

  const busy = running;
  const listed = question?.listed && <ActionArguments args={question.listed} />;

  return (
    <Modal open={open} onClose={handleClose} title="Execute Workflow" wide>
      <div className="space-y-4">
        {question && question.forReviewer && (
          <WaitingForReviewer
            goesOnHere={!!question.runId}
            state={question.state}
            stopping={stopping}
            onStop={handleStop}
            onLeave={leaveQuestion}
          >
            <ActionReview
              metadata={question.metadata}
              fallback={isAboutTool(question.metadata) ? listed : <QuestionText text={question.text} />}
            />
          </WaitingForReviewer>
        )}

        {deciding && (
          // Another question gets a new card: a comment or a second click was not meant for it.
          <ActionReviewCard
            key={question!.id}
            metadata={question!.metadata}
            fallback={listed}
            onAnswer={handleDecision}
          />
        )}

        {!waiting && !deciding && (
          <div ref={boxRef} className="space-y-4">
            {question && (
              <div role="status" className="rounded-lg border border-spotify-gray bg-spotify-gray/40 p-3">
                <p className="text-xs text-spotify-silver mb-1">The workflow asks</p>
                <QuestionText text={question.text} />
              </div>
            )}

            <Input
              label={question ? 'Your answer' : 'Message'}
              placeholder={question ? 'Enter your answer...' : 'Enter your message...'}
              value={message}
              onChange={(e) => setMessage(e.target.value)}
              onKeyDown={(e) => { if (e.key === 'Enter' && !busy && canRun) handleRun(); }}
              aria-describedby={failedCount > 0 ? heldId : undefined}
            />

            <AttachmentBar
              files={pendingFiles.map((p) => p.file)}
              onAdd={handleAddFiles}
              onRemove={handleRemoveFile}
              disabled={busy}
            />
          </div>
        )}

        {notice && <p role="status" className="text-sm text-spotify-silver">{notice}</p>}

        {pendingFiles.length > 0 && (
          <div className="flex flex-wrap gap-1.5">
            {pendingFiles.map((p, idx) => (p.status === 'error' ? (
              <div
                key={`${p.file.name}-${idx}`}
                className="flex w-full items-start gap-2 rounded-lg border border-red-500/20 bg-red-500/10 px-3 py-2 text-xs text-spotify-silver"
              >
                <AlertCircle size={14} className="mt-0.5 shrink-0 text-spotify-red" aria-hidden />
                <p role="alert" className="min-w-0 [overflow-wrap:anywhere]">
                  <span className="font-medium text-spotify-red">{p.file.name} was not attached.</span> {p.error?.message}
                </p>
              </div>
            ) : (
              <span
                key={`${p.file.name}-${idx}`}
                className="inline-flex items-center gap-1 px-2 py-0.5 rounded text-[11px] bg-spotify-gray/50 text-spotify-silver"
              >
                {p.file.name}
                {p.status === 'uploading'
                  ? <Loader2 size={10} className="animate-spin text-spotify-green" />
                  : <Check size={10} className="text-spotify-green" />}
              </span>
            )))}
          </div>
        )}

        {failedCount > 0 && (
          <p id={heldId} className="text-xs text-spotify-silver">
            To {question ? 'send your answer' : 'run the workflow'}, remove the{' '}
            {failedCount > 1 ? 'files that were' : 'file that was'} not attached.
          </p>
        )}

        {threadId && (
          <p className="text-xs text-spotify-lightgray">
            Thread: <span className="text-spotify-silver font-mono">{threadId}</span>
          </p>
        )}

        {!waiting && (
          <div className="flex items-center gap-2">
            {!running ? !deciding && (
              <Button onClick={handleRun} disabled={!canRun} aria-describedby={failedCount > 0 ? heldId : undefined}>
                <Play size={14} /> {anyUploading ? 'Uploading...' : question ? 'Send answer' : 'Run'}
              </Button>
            ) : (
              <Button variant="danger" onClick={firstPress(handleStop)} disabled={stopping}>
                <Square size={14} /> {stopping ? 'Stopping...' : 'Stop'}
              </Button>
            )}
            {!deciding && <VoiceRecorder onRecorded={handleVoiceRecorded} disabled={busy || anyUploading} />}
          </div>
        )}

        <div
          ref={outputRef}
          className="bg-spotify-black border border-spotify-gray rounded-lg p-4
            min-h-[200px] max-h-[400px] overflow-y-auto font-mono text-xs"
        >
          {chunks.length === 0 && !error && (
            <p className="text-spotify-lightgray">Output will appear here...</p>
          )}

          {chunks.map((c, i) => (
            <div key={i} className="mb-1">
              {c.type === 'thread_id' && (
                <span className="text-spotify-lightgray">
                  [thread] {c.thread_id}
                </span>
              )}
              {c.type === 'thinking' && (
                <div>
                  <span className="text-purple-400">[{c.node} thinking]</span>{' '}
                  <span className="text-purple-300/70">{c.content}</span>
                </div>
              )}
              {c.type === 'chunk' && (
                <div>
                  <span className="text-spotify-green">[{c.node}]</span>{' '}
                  <span className="text-spotify-silver">{c.content}</span>
                </div>
              )}
              {c.type === 'doc_progress' && (
                <div>
                  <span className="text-blue-400">[doc]</span>{' '}
                  <span className="text-spotify-silver">Processing {c.filename}...</span>
                </div>
              )}
              {c.type === 'doc_done' && (
                <span className="text-blue-400">[doc done] {c.filename}</span>
              )}
              {c.type === 'interrupt' && (
                <span className="text-spotify-silver">
                  [question] {c.interrupt_prompt}
                </span>
              )}
              {c.type === 'done' && (
                <span className="text-spotify-green font-bold">[done]</span>
              )}
              {c.type === 'terminated' && (
                <div>
                  <span className="text-spotify-yellow">{c.closed ? '[question closed]' : '[stopped]'}</span>
                  {c.message && <p className="text-spotify-silver">{c.message}</p>}
                </div>
              )}
            </div>
          ))}

          {running && (
            <div className="flex items-center gap-2 text-spotify-green mt-2">
              <Loader2 size={12} className="animate-spin" />
              Running...
            </div>
          )}

          {error && <p role="alert" className="text-spotify-red mt-2">{error}</p>}
        </div>

        {finalResponse && (
          <div className="bg-spotify-gray rounded-lg p-4">
            <p className="text-xs text-spotify-lightgray uppercase tracking-wider mb-2">Final Response</p>
            <p className="text-sm text-spotify-white whitespace-pre-wrap">{finalResponse}</p>
          </div>
        )}
      </div>
    </Modal>
  );
}
