import { useState, useRef, useEffect, useCallback } from 'react';
import Modal from '../shared/Modal';
import Input from '../shared/Input';
import Button from '../shared/Button';
import AttachmentBar from '../shared/AttachmentBar';
import VoiceRecorder from '../shared/VoiceRecorder';
import { uploadAttachment } from '../../api/execution';
import { startRun, subscribeRunEvents, terminateRun } from '../../api/runs';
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
  const controllerRef = useRef<AbortController | null>(null);
  const outputRef = useRef<HTMLDivElement>(null);
  const runIdRef = useRef<string | null>(null);

  const anyUploading = pendingFiles.some((p) => p.status === 'uploading');

  useEffect(() => {
    if (outputRef.current) {
      outputRef.current.scrollTop = outputRef.current.scrollHeight;
    }
  }, [chunks]);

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

  const handleRun = async () => {
    if (!message.trim() && pendingFiles.length === 0) return;
    if (anyUploading) return;
    setRunning(true);
    setChunks([]);
    setFinalResponse('');
    setError('');

    const attachments = pendingFiles
      .filter((p) => p.status === 'uploaded' && p.attachment)
      .map((p) => p.attachment!);

    try {
      const runResult = await startRun(
        workflowId,
        message.trim(),
        threadId || undefined,
        attachments.length > 0 ? attachments : undefined,
      );
      setThreadId(runResult.thread_id);
      runIdRef.current = runResult.run_id;
      const ctrl = subscribeRunEvents(
        runResult.run_id,
        (event) => {
          const e = event as StreamChunk;
          if (e.type === 'thread_id' && e.thread_id) {
            setThreadId(e.thread_id);
          }
          if (e.type === 'done' && e.response) {
            setFinalResponse(e.response);
          }
          setChunks((prev) => [...prev, e]);
        },
        (err) => {
          setError(err.message);
          setRunning(false);
        },
        () => setRunning(false),
      );
      controllerRef.current = ctrl;
    } catch (err: any) {
      setError(err.message || 'Failed to start run');
      setRunning(false);
    }
  };

  const handleStop = async () => {
    controllerRef.current?.abort();
    if (runIdRef.current) {
      try {
        await terminateRun(runIdRef.current);
      } catch { /* best-effort */ }
    }
    setRunning(false);
  };

  const handleClose = () => {
    controllerRef.current?.abort();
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
        <Input
          label="Message"
          placeholder="Enter your message..."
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

        <div className="flex items-center gap-2">
          {!running ? (
            <Button onClick={handleRun} disabled={!canRun}>
              <Play size={14} /> {anyUploading ? 'Uploading...' : 'Run'}
            </Button>
          ) : (
            <Button variant="danger" onClick={handleStop}>
              <Square size={14} /> Stop
            </Button>
          )}
          <VoiceRecorder onRecorded={handleVoiceRecorded} disabled={busy || anyUploading} />
        </div>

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
              {c.type === 'done' && (
                <span className="text-spotify-green font-bold">[done]</span>
              )}
              {c.type === 'terminated' && (
                <span className="text-spotify-yellow">[terminated]</span>
              )}
            </div>
          ))}

          {running && (
            <div className="flex items-center gap-2 text-spotify-green mt-2">
              <Loader2 size={12} className="animate-spin" />
              Running...
            </div>
          )}

          {error && <p className="text-spotify-red mt-2">{error}</p>}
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
