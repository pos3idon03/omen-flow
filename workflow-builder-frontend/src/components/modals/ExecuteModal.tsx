import { useState, useRef, useEffect, useCallback } from 'react';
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
import { isForReviewer, isLastEvent, isQuestionOutdated, LEFT_QUESTION, openQuestionOf } from '../../utils/runQuestions';
import { toolQuestionOf, type ToolQuestion } from '../../utils/actionReview';
import type { ApprovalDecision, ApprovalMetadata } from '../../types/approval';
import type { Attachment } from '../../types/execution';
import { Play, Square, Loader2, Check, AlertCircle } from 'lucide-react';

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
  response?: string;
  thread_id?: string;
  message?: string;
  /** On an error: which refusal it is, and the question that is open instead. */
  code?: string;
  question?: StreamChunk;
  interrupt_content?: string;
  notification_channel?: string;
  resume_run_id?: string;
  /** Set here: the run only waited, so it was its question that ended. */
  closed?: boolean;
}

/** What a run asked, and who answers it. */
interface Question {
  interruptId?: string;
  text: string;
  forReviewer: boolean;
  goesOnHere: boolean;
  /** Set when it is about a tool. */
  tool: ApprovalMetadata | null;
  /** A warning of the approval, which a question without a tool can have too. */
  note?: string;
  /** The arguments as the event lists them: the server cuts them, so they are shown only without the whole ones. */
  listed?: Record<string, string>;
  state?: ReviewState;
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
  const deciding = !waiting && !!question?.tool;
  useFocusAfterQuestion(waiting || deciding, running, boxRef);

  const clearQuestion = () => {
    controllerRef.current?.abort();
    reset();
    setQuestion(null);
    setNotice('');
  };

  const leaveQuestion = () => {
    clearQuestion();
    // The old conversation still waits for the answer.
    setThreadId('');
    setNotice(LEFT_QUESTION);
  };

  const anyUploading = pendingFiles.some((p) => p.status === 'uploading');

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
    async (file: File, index: number) => {
      try {
        const res = await uploadAttachment(file, { workflowId });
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
    },
    [workflowId],
  );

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

  const handleRemoveFile = useCallback((index: number) => {
    setPendingFiles((prev) => prev.filter((_, i) => i !== index));
  }, []);

  const handleVoiceRecorded = useCallback(
    (file: File) => {
      handleAddFiles([file]);
    },
    [handleAddFiles],
  );

  /** Shows a question, whether its event or a refused answer brought it. */
  const ask = (e: StreamChunk) => {
    const forReviewer = isForReviewer(e.notification_channel);
    if (e.thread_id) setThreadId(e.thread_id);
    setQuestion({
      interruptId: e.interrupt_id,
      text: e.interrupt_content || e.interrupt_prompt || '',
      forReviewer,
      goesOnHere: !!e.resume_run_id,
      tool: toolQuestionOf(e),
      note: e.approval_metadata?.note,
      listed: e.tool_args,
    });
    if (forReviewer && e.resume_run_id) follow(e.resume_run_id, true);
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
          const open = openQuestionOf(e);
          if (open) ask(open);
        }
        if (e.type === 'interrupt') {
          ask(e);
          if (!isForReviewer(e.notification_channel)) {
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
      setError((err as Error).message || 'Failed to start run');
      if (isQuestionOutdated(err)) setQuestion(null);
      const open = openQuestionOf(err as StreamChunk);
      if (open) ask(open);
      setRunning(false);
    }
  };

  const handleRun = async () => {
    if (!message.trim() && pendingFiles.length === 0) return;
    if (anyUploading) return;
    const attachments = pendingFiles
      .filter((p) => p.status === 'uploaded' && p.attachment)
      .map((p) => p.attachment!);
    const files = attachments.length > 0 ? attachments : undefined;

    if (question) {
      await begins(() => resumeRun(workflowId, threadId, message.trim(), files, question.interruptId));
      return;
    }
    setChunks([]);
    setFinalResponse('');
    await begins(() => startRun(workflowId, message.trim(), threadId || undefined, files));
  };

  /** The server reads the comment of a rejection after the colon. */
  const handleDecision = async (decision: ApprovalDecision, comment?: string) => {
    const answer = decision === 'rejected' && comment ? `rejected: ${comment}` : decision;
    await begins(() => resumeRun(workflowId, threadId, answer, undefined, question?.interruptId));
  };

  const handleStop = () => {
    const runId = runIdRef.current;
    if (runId) {
      setError('');
      setNotice('');
      void stop(() => terminateRun(runId));
    } else if (waiting) {
      // A refused answer brought this question, so no run is known here.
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
    onClose();
  };

  const busy = running;
  const listed = question?.listed && <ActionArguments args={question.listed} />;
  const review = question?.tool
    ? <ActionReview metadata={question.tool} fallback={listed} />
    : <ActionReview metadata={{ note: question?.note }} fallback={<QuestionText text={question?.text ?? ''} />} />;
  const canRun = (message.trim() || pendingFiles.length > 0) && !anyUploading;

  const StatusIcon = ({ status }: { status: UploadStatus }) => {
    if (status === 'uploading') return <Loader2 size={10} className="animate-spin text-spotify-green" />;
    if (status === 'uploaded') return <Check size={10} className="text-spotify-green" />;
    return <AlertCircle size={10} className="text-spotify-red" />;
  };

  return (
    <Modal open={open} onClose={handleClose} title="Execute Workflow" wide>
      <div className="space-y-4">
        {question && question.forReviewer && (
          <WaitingForReviewer
            goesOnHere={question.goesOnHere}
            state={question.state}
            stopping={stopping}
            onStop={handleStop}
            onLeave={leaveQuestion}
          >
            {review}
          </WaitingForReviewer>
        )}

        {deciding && (
          // Another question gets a new card: a comment or a second click was not meant for it.
          <ActionReviewCard
            key={question!.interruptId}
            metadata={question!.tool!}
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
            {pendingFiles.map((p, idx) => (
              <span
                key={`${p.file.name}-${idx}`}
                className={`inline-flex items-center gap-1 px-2 py-0.5 rounded text-[11px] ${
                  p.status === 'error'
                    ? 'bg-red-500/10 text-red-400'
                    : 'bg-spotify-gray/50 text-spotify-silver'
                }`}
              >
                {p.file.name}
                <StatusIcon status={p.status} />
              </span>
            ))}
          </div>
        )}

        {threadId && (
          <p className="text-xs text-spotify-lightgray">
            Thread: <span className="text-spotify-silver font-mono">{threadId}</span>
          </p>
        )}

        {!waiting && (
          <div className="flex items-center gap-2">
            {!running ? !deciding && (
              <Button onClick={handleRun} disabled={!canRun}>
                <Play size={14} /> {anyUploading ? 'Uploading...' : question ? 'Send answer' : 'Run'}
              </Button>
            ) : (
              <Button variant="danger" onClick={handleStop} disabled={stopping}>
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
                  <span className="text-spotify-silver">Processing {c.content || ''}...</span>
                </div>
              )}
              {c.type === 'doc_done' && (
                <span className="text-blue-400">[doc done]</span>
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
