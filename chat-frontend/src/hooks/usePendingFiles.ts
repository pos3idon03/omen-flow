import { useCallback, useState } from 'react';
import { uploadAttachment } from '../api/chat';
import type { Attachment } from '../types/execution';

export interface PendingFile {
  file: File;
  status: 'uploading' | 'uploaded' | 'error';
  attachment?: Attachment;
  error?: Error;
}

/** The files of a message that came back. They are uploaded already. */
export const toPending = (attachments: Attachment[]): PendingFile[] => attachments.map((attachment) => ({
  file: new File([], attachment.original_name, { type: attachment.mime_type }), status: 'uploaded', attachment,
}));

/** Files of a message that is not sent yet. Each one is uploaded as soon as it is added. */
export function usePendingFiles() {
  const [pendingFiles, setPendingFiles] = useState<PendingFile[]>([]);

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

  const addFiles = useCallback((files: File[]) => {
    setPendingFiles((prev) => [...prev, ...files.map((file) => ({ file, status: 'uploading' as const }))]);
    files.forEach(uploadFile);
  }, [uploadFile]);

  const retryFile = useCallback((file: File) => {
    setPendingFiles((prev) => prev.map((p) => (p.file === file ? { file, status: 'uploading' } : p)));
    void uploadFile(file);
  }, [uploadFile]);

  const removeFile = useCallback((index: number) => {
    setPendingFiles((prev) => prev.filter((_, i) => i !== index));
  }, []);

  return {
    pendingFiles,
    setPendingFiles,
    addFiles,
    retryFile,
    removeFile,
    failedCount: pendingFiles.filter((p) => p.status === 'error').length,
    anyUploading: pendingFiles.some((p) => p.status === 'uploading'),
    hasFiles: pendingFiles.some((p) => p.status !== 'error'),
    attachments: pendingFiles.flatMap((p) => (p.status === 'uploaded' && p.attachment ? [p.attachment] : [])),
  };
}
