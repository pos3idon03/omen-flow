import { useState, useRef, useEffect, useCallback } from 'react';
import Modal from '../shared/Modal';
import Input from '../shared/Input';
import Button from '../shared/Button';
import AttachmentBar from '../shared/AttachmentBar';
import VoiceRecorder from '../shared/VoiceRecorder';
import { uploadAttachment } from '../../api/execution';
import WaitingForReviewer from '../shared/WaitingForReviewer';
import { followRun, resumeRun, startRun, terminateRun } from '../../api/runs';
import { isForReviewer, isLastEvent, isNoQuestionLeft, isStopComplete } from '../../utils/runQuestions';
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
}

/** What a run asked, and who answers it. */
interface Question {
  text: string;
  forReviewer: boolean;
  goesOnHere: boolean;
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
  const [question, setQuestion] = useState<Question | null>(null);
  const [stopping, setStopping] = useState(false);
  const controllerRef = useRef<AbortController | null>(null);
  const outputRef = useRef<HTMLDivElement>(null);
  const runIdRef = useRef<string | null>(null);

  const anyUploading = pendingFiles.some((p) => p.status === 'uploading');

  useEffect(() => {
    if (outputRef.current) {
      outputRef.current.scrollTop = outputRef.current.scrollHeight;
    }
  }, [chunks]);

  // Nothing is left to stop once a run has ended.
  useEffect(() => {
    if (!running) setStopping(false);
  }, [running]);

  useEffect(() => {
    if (!open) {
      controllerRef.current?.abort();
      controllerRef.current = null;
    }
  }, [open]);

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

  const follow = (runId: string) => {
    controllerRef.current?.abort();
    runIdRef.current = runId;
    controllerRef.current = followRun(
      runId,
      (event) => {
        const e = event as StreamChunk;
        setQuestion(null);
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
          });
          if (forReviewer) {
            if (e.resume_run_id) follow(e.resume_run_id);
          } else {
            // The box is for the answer now, and the files were already read.
            setMessage('');
            setPendingFiles([]);
          }
        }
        setChunks((prev) => [...prev, e]);
      },
      (err) => {
        setError(err.message);
        setQuestion(null);
        setRunning(false);
      },
    );
  };

  const handleRun = async () => {
    if (!message.trim() && pendingFiles.length === 0) return;
    if (anyUploading) return;
    const answering = question;
    setRunning(true);
    setError('');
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
      setThreadId(run.thread_id);
      setQuestion(null);
      follow(run.run_id);
    } catch (err) {
      const reason = (err as Error).message || 'Failed to start run';
      setError(reason);
      if (isNoQuestionLeft(reason)) setQuestion(null);
      setRunning(false);
    }
  };

  const waiting = question?.forReviewer ?? false;
  const waitingRef = useRef(waiting);
  waitingRef.current = waiting;

  const handleStop = async () => {
    if (!runIdRef.current) return;
    const runId = runIdRef.current;
    setStopping(true);
    setError('');
    try {
      const result = await terminateRun(runId);
      if (!result.terminated) {
        setError(result.message || 'Nothing was stopped.');
        setStopping(false);
      } else if (waitingRef.current && !isStopComplete(result.message)) {
        setError(result.message);
        setStopping(false);
      } else if (waitingRef.current) {
        // A run that only waits has no stream of its own to say it.
        controllerRef.current?.abort();
        setQuestion(null);
        setRunning(false);
        setStopping(false);
        setChunks((prev) => [...prev, { type: 'terminated' }]);
      }
      // Otherwise the last event says how it ended: it can still be a question.
    } catch (err) {
      setError((err as Error).message);
      setStopping(false);
    }
  };

  const handleClose = () => {
    controllerRef.current?.abort();
    setRunning(false);
    setStopping(false);
    setQuestion(null);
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
          <WaitingForReviewer goesOnHere={question.goesOnHere} stopping={stopping} onStop={handleStop}>
            {question.text && (
              <p className="text-sm text-spotify-silver whitespace-pre-wrap max-h-40 overflow-y-auto">{question.text}</p>
            )}
          </WaitingForReviewer>
        )}

        {!waiting && (
          <>
            {question && (
              <div role="status" className="rounded-lg border border-spotify-gray bg-spotify-gray/40 p-3">
                <p className="text-xs text-spotify-silver mb-1">The workflow asks</p>
                <p className="text-sm text-spotify-white whitespace-pre-wrap">{question.text}</p>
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
          </>
        )}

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
                  <span className="text-spotify-yellow">[stopped]</span>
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
