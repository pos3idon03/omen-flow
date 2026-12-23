import { useState, useRef, useEffect, useCallback, useId } from 'react';
import Modal from '../shared/Modal';
import Input from '../shared/Input';
import Button from '../shared/Button';
import AttachmentBar from '../shared/AttachmentBar';
import ChatMarkdown from '../shared/ChatMarkdown';
import VoiceRecorder from '../shared/VoiceRecorder';
import { terminateThread, uploadAttachment } from '../../api/execution';
import ActionArguments, { VisibleText } from '../shared/ActionArguments';
import ActionReview, { ActionReviewCard } from '../shared/ActionReview';
import LostConnection, { type RunConnection } from '../shared/LostConnection';
import RequestText from '../shared/RequestText';
import UnsentStops from '../shared/UnsentStops';
import WaitingForReviewer from '../shared/WaitingForReviewer';
import { waitForReviewer, type ReviewState } from '../../api/waitForReviewer';
import { askForRun } from '../../api/askForRun';
import { lookForEnd } from '../../api/lookForEnd';
import type { Connection } from '../../api/sse';
import { useFocusAfterQuestion } from '../../hooks/useFocusAfterQuestion';
import { useStop } from '../../hooks/useStop';
import { sendStop, stopAsked } from '../../stores/unsentStops';
import { useWaitsForPlace, WAITS_FOR_PLACE } from '../../hooks/useWaitsForPlace';
import {
  followRun, getLatestRun, resumeRun, startRun, terminateRun, type LatestRun, type RunEvent, type StartRunResponse,
} from '../../api/runs';
import { isConversationGone, LOST_REQUEST, mayHaveBegun } from '../../utils/failedRequest';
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
  /** Of 'status': what an agent does now. */
  label?: string;
  /** Set here: the run only waited, so it was its question that ended. */
  closed?: boolean;
}

const NOT_FOLLOWED = 'This run can no longer be followed here.';
const NEXT_IS_NEW = 'The next Run starts a new conversation.';

/** What the person wrote. */
function OwnText({ text }: { text: string }) {
  if (!text) return null;
  return (
    <p className="text-sm text-ink whitespace-pre-wrap break-words max-h-40 overflow-y-auto">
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
  const [status, setStatus] = useState('');
  const [finalResponse, setFinalResponse] = useState('');
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [question, setQuestion] = useState<Question | null>(null);
  const [connection, setConnection] = useState<RunConnection>('open');
  /** Asking: the run has no id yet. Queued: it has not said anything yet. */
  const [stage, setStage] = useState<'asking' | 'queued' | 'begun'>('begun');
  const waitsForPlace = useWaitsForPlace(running && stage === 'queued' && connection === 'open');
  /** The run that was found when the dialog was opened. */
  const [found, setFound] = useState<LatestRun | null>(null);
  const [check, setCheck] = useState<'' | 'checking' | 'failed'>('');
  /** What the run on the screen was given. It stays in the box until the run asks something. */
  const sentRef = useRef<{ text: string; files: File[] }>({ text: '', files: [] });
  const controllerRef = useRef<AbortController | null>(null);
  const outputRef = useRef<HTMLDivElement>(null);
  const boxRef = useRef<HTMLDivElement>(null);
  const heldId = useId();
  const runIdRef = useRef<string | null>(null);
  /** The run that is being started, and whether to stop it at once. */
  const startRef = useRef<{ stop: boolean; run?: ReturnType<typeof askForRun> } | null>(null);
  const waiting = question?.forReviewer ?? false;
  const waitingRef = useRef(waiting);
  waitingRef.current = waiting;

  const { stopping, stop, settle, reset } = useStop({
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
    setNotice(`${question?.state === 'expired' ? ANSWERED_LONG_AGO : LEFT_QUESTION} ${NEXT_IS_NEW}`);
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

  const lookRef = useRef<() => Promise<void>>(async () => {});
  useEffect(() => {
    if (!open) return;
    void lookRef.current();
    return () => controllerRef.current?.abort();
  }, [open, workflowId]);

  useEffect(() => () => {
    startRef.current = null;
  }, []);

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

  const show = (next: Question | null, askedIn = threadId) => {
    setQuestion(next);
    if (next?.forReviewer && next.runId) follow(next.runId, askedIn, true);
  };

  /** `answered` is the question whose answer was refused. */
  const refuse = (reason: unknown, answered: Question | null, askedIn?: string) => {
    runIdRef.current = null;
    setMessage((prev) => keptText(prev, reason));
    show(afterRefusal(answered, reason), askedIn);
  };

  /**
   * Shows the latest run of this dialog: one that is at work is followed from its first event. `gone` is the conversation
   * of a run that has ended while nobody was connected, and whose events the server has let go.
   */
  const look = async (gone?: string) => {
    controllerRef.current?.abort();
    const { signal } = (controllerRef.current = new AbortController());
    setCheck('checking');
    let run: LatestRun | null;
    try {
      run = await getLatestRun(workflowId);
      if (gone && run?.thread_id !== gone) run = null;
    } catch {
      if (!signal.aborted) setCheck('failed');
      return;
    }
    // Another run was started meanwhile: that one stays.
    if (signal.aborted) return;
    setCheck('');
    setFound(gone ? null : run);
    if (gone && !run?.is_running && !run?.is_waiting) setNotice(NOT_FOLLOWED);
    if (!run) return;
    if (run.is_waiting && run.open_question) {
      setThreadId(run.thread_id);
      show(questionOf(run.open_question), run.thread_id);
      return;
    }
    if (!run.is_running) {
      setFinalResponse(run.response ?? '');
      setError(run.error ?? '');
      if (!gone) setNotice(run.response || run.error ? NEXT_IS_NEW : `It has ended without an answer. ${NEXT_IS_NEW}`);
      return;
    }
    setThreadId(run.thread_id);
    setRunning(true);
    follow(run.run_id, run.thread_id);
  };
  lookRef.current = look;

  const showSaved = (runThread: string) => {
    clearQuestion();
    setRunning(false);
    void look(runThread);
  };

  const follow = (runId: string, runThread: string, afterReview = false) => {
    controllerRef.current?.abort();
    runIdRef.current = runId;
    let onlyWaited = afterReview;
    const end = lookForEnd(runId, () => showSaved(runThread), afterReview ? undefined : Date.now());
    const watch = {
      onEvent: (event: RunEvent) => {
        const e: StreamChunk = { ...event, closed: onlyWaited };
        onlyWaited = false;
        end.onEvent(e.type);
        setStage('begun');
        // A question can still be ended by a stop that was not answered yet.
        if (e.type === 'interrupt') settle();
        else if (isLastEvent(e.type)) reset();
        setQuestion(null);
        setNotice('');
        setRunning(!isLastEvent(e.type));
        if (e.type === 'status') setStatus(e.label ?? '');
        if (e.type === 'thread_id' && e.thread_id) setThreadId(e.thread_id);
        if (e.type === 'done' && e.response) setFinalResponse(e.response);
        if (e.type === 'error') {
          setError(e.message || 'The run failed');
          refuse(e, null, runThread);
        }
        if (e.type === 'interrupt') {
          const asked = questionOf(e);
          show(asked, runThread);
          if (!asked.forReviewer) {
            // The box is for the answer now, and the files were already read.
            const { text, files } = sentRef.current;
            setMessage((prev) => (prev === text ? '' : prev));
            setPendingFiles((prev) => prev.filter((p) => !files.includes(p.file)));
          }
        }
        // It has its own line, and comes again and again while a video is made.
        if (e.type !== 'status') setChunks((prev) => [...prev, e]);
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
      onConnection: (next: Connection) => {
        setConnection(next);
        end.onConnection(next, controller.signal);
      },
    };
    setConnection('open');
    setStatus('');
    setStage(afterReview ? 'begun' : 'queued');
    const controller = afterReview
      ? waitForReviewer(runId, watch)
      : followRun(runId, watch.onEvent, watch.onError, undefined, undefined, watch.onConnection);
    controllerRef.current = controller;
  };

  /** Starts a run, or answers the question of one, and shows what follows. */
  const begins = async (request: (requestId: string) => Promise<StartRunResponse>) => {
    const starting: NonNullable<typeof startRef.current> = { stop: false };
    startRef.current = starting;
    sentRef.current = { text: message, files: pendingFiles.map((p) => p.file) };
    controllerRef.current?.abort();
    setCheck('');
    setStage('asking');
    runIdRef.current = null;
    reset();
    setRunning(true);
    setConnection('open');
    setError('');
    setNotice('');
    try {
      // A stop that was pressed is also for a request whose dialog is closed.
      const isWanted = () => startRef.current === starting || starting.stop;
      starting.run = askForRun(request, isWanted, () => setConnection('unsent'));
      const run = await starting.run;
      // Closed in the meantime.
      if (!run || startRef.current !== starting) return;
      setThreadId(run.thread_id);
      setQuestion(null);
      follow(run.run_id, run.thread_id);
    } catch (err) {
      if (startRef.current !== starting) return;
      setError(mayHaveBegun(err) ? LOST_REQUEST : (err as Error).message || 'Failed to start run');
      const isGone = isConversationGone(err);
      refuse(err, isGone ? null : question);
      setRunning(false);
      if (!isGone) return;
      setThreadId('');
      setError(`${(err as Error).message} ${NEXT_IS_NEW}`);
    }
  };

  const handleRun = async () => {
    if (!canRun) return;
    const attachments = pendingFiles
      .filter((p) => p.status === 'uploaded' && p.attachment)
      .map((p) => p.attachment!);
    const files = attachments.length > 0 ? attachments : undefined;

    if (question) {
      await begins((requestId) => resumeRun(workflowId, threadId, message.trim(), files, question.id, requestId));
      return;
    }
    setChunks([]);
    setFinalResponse('');
    setFound(null);
    await begins((requestId) => startRun(workflowId, message.trim(), threadId || undefined, files, requestId));
  };

  /** The server reads the comment of a rejection after the colon. */
  const handleDecision = async (decision: ApprovalDecision, comment?: string) => {
    const answer = decision === 'rejected' && comment ? `rejected: ${comment}` : decision;
    await begins((requestId) => resumeRun(workflowId, threadId, answer, undefined, question?.id, requestId));
  };

  const handleStop = () => {
    const runId = runIdRef.current;
    if (runId) {
      setError('');
      setNotice('');
      void stop(() => sendStop(() => terminateRun(runId)));
    } else if (waiting) {
      // After a refusal only the conversation is known, not the run that waits.
      setError('');
      setNotice('');
      void stop(() => terminateThread(threadId));
    } else if (startRef.current) {
      // It has no id yet: stopped as soon as it has one.
      const asked = startRef.current;
      asked.stop = true;
      void stop(() => stopAsked(asked.run, terminateRun));
    }
  };

  /** Takes the run off the screen. It goes on, and no text may answer a question that is not on the screen. */
  const clear = () => {
    startRef.current = null;
    runIdRef.current = null;
    clearQuestion();
    setRunning(false);
    setThreadId('');
    setChunks([]);
    setFinalResponse('');
    setError('');
    setFound(null);
    setCheck('');
  };

  const handleNew = () => {
    clear();
    setNotice(`${running ? 'The run before goes on on the server. ' : ''}${NEXT_IS_NEW}`);
    boxRef.current?.querySelector('input')?.focus();
  };

  const handleClose = () => {
    clear();
    onClose();
  };

  const busy = running;
  const listed = question?.listed && <ActionArguments args={question.listed} />;

  return (
    <Modal open={open} onClose={handleClose} title="Execute Workflow" wide>
      <div className="space-y-4">
        {/* The one of the page is behind the dialog. */}
        <UnsentStops />
        {found && (
          <div className="rounded-lg border border-line bg-surface-sunken/60 p-3">
            <p className="text-xs text-ink-muted">
              Your last run{found.started_at && `, started ${new Date(found.started_at).toLocaleString()}`}
            </p>
            {found.message && <div className="mt-1"><OwnText text={found.message} /></div>}
          </div>
        )}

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
              fallback={isAboutTool(question.metadata) ? listed : <RequestText text={question.text} metadata={question.metadata} />}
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
              <div role="status">
                <p className="text-xs text-ink-muted mb-1">The workflow asks</p>
                <RequestText text={question.text} metadata={question.metadata} />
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

        {notice && <p role="status" className="text-sm text-ink-muted">{notice}</p>}

        {pendingFiles.length > 0 && (
          <div className="flex flex-wrap gap-1.5">
            {pendingFiles.map((p, idx) => (p.status === 'error' ? (
              <div
                key={`${p.file.name}-${idx}`}
                className="flex w-full items-start gap-2 rounded-lg border border-danger/40 bg-danger-soft px-3 py-2 text-xs text-ink-muted"
              >
                <AlertCircle size={14} className="mt-0.5 shrink-0 text-danger" aria-hidden />
                <p role="alert" className="min-w-0 [overflow-wrap:anywhere]">
                  <span className="font-medium text-danger">{p.file.name} was not attached.</span> {p.error?.message}
                </p>
              </div>
            ) : (
              <span
                key={`${p.file.name}-${idx}`}
                className="inline-flex items-center gap-1 px-2 py-0.5 rounded text-xs bg-surface-sunken text-ink-muted"
              >
                {p.file.name}
                {p.status === 'uploading'
                  ? <Loader2 size={10} className="animate-spin text-accent-ink" />
                  : <Check size={10} className="text-success" />}
              </span>
            )))}
          </div>
        )}

        {failedCount > 0 && (
          <p id={heldId} className="text-xs text-ink-muted">
            To {question ? 'send your answer' : 'run the workflow'}, remove the{' '}
            {failedCount > 1 ? 'files that were' : 'file that was'} not attached.
          </p>
        )}

        {threadId && (
          <p className="text-xs text-ink-subtle">
            Thread: <span className="text-ink-muted font-mono">{threadId}</span>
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
            {threadId && (
              <Button variant="secondary" onClick={handleNew} disabled={running && stage === 'asking'}>New run</Button>
            )}
            {!deciding && <VoiceRecorder onRecorded={handleVoiceRecorded} disabled={busy || anyUploading} />}
          </div>
        )}

        <div
          ref={outputRef}
          className="bg-canvas border border-line rounded-lg p-4
            min-h-[200px] max-h-[400px] overflow-y-auto font-mono text-xs"
        >
          {chunks.length === 0 && !error && check !== 'failed' && (
            <p role="status" className="text-ink-subtle">
              {check === 'checking' ? 'Checking for a run that is still at work…' : 'Output will appear here...'}
            </p>
          )}

          {check === 'failed' && (
            <div className="space-y-2">
              <p role="alert" className="text-danger">
                Whether your last run is still at work could not be checked. Look again before you start it a second time.
              </p>
              <Button size="sm" variant="secondary" onClick={() => void look()}>Try again</Button>
            </div>
          )}

          {chunks.map((c, i) => (
            <div key={i} className="mb-1">
              {c.type === 'thread_id' && (
                <span className="text-ink-subtle">
                  [thread] {c.thread_id}
                </span>
              )}
              {c.type === 'thinking' && (
                <div>
                  <span className="text-accent-ink">[{c.node} thinking]</span>{' '}
                  <span className="text-accent-ink">{c.content}</span>
                </div>
              )}
              {c.type === 'chunk' && (
                <div>
                  <span className="text-accent-ink">[{c.node}]</span>{' '}
                  <span className="text-ink-muted">{c.content}</span>
                </div>
              )}
              {c.type === 'doc_progress' && (
                <div>
                  <span className="text-info">[doc]</span>{' '}
                  <span className="text-ink-muted">Processing {c.filename}...</span>
                </div>
              )}
              {c.type === 'doc_done' && (
                <span className="text-info">[doc done] {c.filename}</span>
              )}
              {c.type === 'interrupt' && (
                <span className="text-ink-muted">
                  [question] {c.interrupt_prompt}
                </span>
              )}
              {c.type === 'done' && (
                <span className="text-success font-semibold">[done]</span>
              )}
              {c.type === 'terminated' && (
                <div>
                  <span className="text-warning">{c.closed ? '[question closed]' : '[stopped]'}</span>
                  {c.message && <p className="text-ink-muted">{c.message}</p>}
                </div>
              )}
            </div>
          ))}

          {running && (
            <div className="flex items-center gap-2 text-accent-ink mt-2">
              <Loader2 size={12} aria-hidden className="animate-spin motion-reduce:animate-none" />
              <span role="status">{waitsForPlace ? WAITS_FOR_PLACE : status || 'Running...'}</span>
            </div>
          )}
          {running && <LostConnection connection={connection} goesOn="The workflow keeps running on the server." />}

          {error && <p role="alert" className="text-danger mt-2">{error}</p>}
        </div>

        {finalResponse && (
          <div className="bg-surface-sunken rounded-lg p-4">
            <p className="text-xs text-ink-subtle mb-2">Final Response</p>
            <ChatMarkdown content={finalResponse} className="max-w-none break-words text-sm text-ink" />
          </div>
        )}
      </div>
    </Modal>
  );
}
