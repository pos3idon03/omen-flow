import { useState, useRef, useEffect, useCallback } from 'react';
import Modal from '../shared/Modal';
import Input from '../shared/Input';
import Button from '../shared/Button';
import AttachmentBar from '../shared/AttachmentBar';
import VoiceRecorder from '../shared/VoiceRecorder';
import { uploadAttachment } from '../../api/execution';
import ActionArguments, { VisibleText } from '../shared/ActionArguments';
import WaitingForReviewer from '../shared/WaitingForReviewer';
import { waitForReviewer, type ReviewState } from '../../api/waitForReviewer';
import { useFocusAfterQuestion } from '../../hooks/useFocusAfterQuestion';
import { useStop } from '../../hooks/useStop';
import { followRun, resumeRun, startRun, terminateRun, type RunEvent } from '../../api/runs';
import { isForReviewer, isLastEvent, isNoQuestionLeft, LEFT_QUESTION } from '../../utils/runQuestions';
import type { Attachment } from '../../types/execution';
import { Play, Square, Loader2, Check, AlertCircle } from 'lucide-react';

interface ExecuteModalProps {
  open: boolean;
  onClose: () => void;
  workflowId: string;
}

interface StreamChunk {
  type: string;
  node?: string;
  name?: string;
  content?: string;
  response?: string;
  thread_id?: string;
  message?: string;
  interrupt_prompt?: string;
  interrupt_content?: string;
  notification_channel?: string;
  resume_run_id?: string;
  tool_name?: string;
  tool_display_name?: string;
  tool_args?: Record<string, string>;
  /** Set here: the run only waited, so it was its question that ended. */
  closed?: boolean;
}

/** What a run asked, and who answers it. */
interface Question {
  text: string;
  forReviewer: boolean;
  goesOnHere: boolean;
  /** The tool that runs after a yes, with its arguments. */
  tool?: { name: string; args: Record<string, string> };
  state?: ReviewState;
}

function QuestionText({ question }: { question: Question }) {
  return (
    <div className="space-y-2">
      {question.text && (
        <p className="text-sm text-spotify-white whitespace-pre-wrap break-words max-h-40 overflow-y-auto">
          <VisibleText text={question.text} />
        </p>
      )}
      {question.tool && (
        <>
          <p className="text-xs text-spotify-silver">
            This tool runs after a yes:{' '}
            <span className="font-semibold text-spotify-white"><VisibleText text={question.tool.name} /></span>
          </p>
          <ActionArguments args={question.tool.args} preview />
        </>
      )}
    </div>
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
  useFocusAfterQuestion(waiting, running, boxRef);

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
        if (e.type === 'error') setError(e.message || 'The run failed');
        if (e.type === 'interrupt') {
          const forReviewer = isForReviewer(e.notification_channel);
          setQuestion({
            text: e.interrupt_content || e.interrupt_prompt || '',
            forReviewer,
            goesOnHere: !!e.resume_run_id,
            tool: e.tool_name && e.tool_args
              ? { name: e.tool_display_name || e.tool_name, args: e.tool_args }
              : undefined,
          });
          if (forReviewer) {
            if (e.resume_run_id) follow(e.resume_run_id, true);
          } else {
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

  const handleRun = async () => {
    if (!message.trim() && pendingFiles.length === 0) return;
    if (anyUploading) return;
    const answering = question;
    const starting = { stop: false };
    startRef.current = starting;
    runIdRef.current = null;
    reset();
    setRunning(true);
    setError('');
    setNotice('');
    if (!answering) {
      setChunks([]);
      setFinalResponse('');
    }

    const attachments = pendingFiles
      .filter((p) => p.status === 'uploaded' && p.attachment)
      .map((p) => p.attachment!);
    const files = attachments.length > 0 ? attachments : undefined;

    try {
      const run = answering
        ? await resumeRun(workflowId, threadId, message.trim(), files)
        : await startRun(workflowId, message.trim(), threadId || undefined, files);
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
      if (isNoQuestionLeft(err)) setQuestion(null);
      setRunning(false);
    }
  };

  const handleStop = () => {
    const runId = runIdRef.current;
    if (runId) {
      setError('');
      setNotice('');
      void stop(() => terminateRun(runId));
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
            <QuestionText question={question} />
          </WaitingForReviewer>
        )}

        {!waiting && (
          <div ref={boxRef} className="space-y-4">
            {question && (
              <div role="status" className="rounded-lg border border-spotify-gray bg-spotify-gray/40 p-3">
                <p className="text-xs text-spotify-silver mb-1">The workflow asks</p>
                <QuestionText question={question} />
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
            {!running ? (
              <Button onClick={handleRun} disabled={!canRun}>
                <Play size={14} /> {anyUploading ? 'Uploading...' : question ? 'Send answer' : 'Run'}
              </Button>
            ) : (
              <Button variant="danger" onClick={handleStop} disabled={stopping}>
                <Square size={14} /> {stopping ? 'Stopping...' : 'Stop'}
              </Button>
            )}
            <VoiceRecorder onRecorded={handleVoiceRecorded} disabled={busy || anyUploading} />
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
