import { useCallback, useState } from 'react';
import type { RAGStoreDetail } from '../../types/rag';
import { useUIStore } from '../../stores/uiStore';
import { useCanBuild } from '../../hooks/useRole';
import * as ragApi from '../../api/rag';
import Button from '../shared/Button';
import { Upload, Trash2, FileText, Loader2, CheckCircle, AlertCircle } from 'lucide-react';

interface Props {
  store: RAGStoreDetail;
  onRefresh: () => void;
}

const DOC_STATUS_ICON: Record<string, React.ReactNode> = {
  uploaded: <FileText size={14} className="text-spotify-silver" />,
  processing: <Loader2 size={14} className="animate-spin text-spotify-yellow" />,
  indexed: <CheckCircle size={14} className="text-spotify-green" />,
  error: <AlertCircle size={14} className="text-spotify-red" />,
};

export default function DataIngestionTab({ store, onRefresh }: Props) {
  const addToast = useUIStore((s) => s.addToast);
  const canBuild = useCanBuild();
  const [uploading, setUploading] = useState(false);
  const [dragOver, setDragOver] = useState(false);

  const handleFiles = useCallback(
    async (files: FileList | null) => {
      if (!files || files.length === 0) return;
      setUploading(true);
      try {
        for (let i = 0; i < files.length; i++) {
          await ragApi.uploadDocument(store.id, files[i]);
        }
        addToast(`${files.length} file(s) uploaded`, 'success');
        onRefresh();
      } catch (err) {
        addToast((err as Error).message, 'error');
      } finally {
        setUploading(false);
      }
    },
    [store.id, addToast, onRefresh],
  );

  const handleDrop = useCallback(
    (e: React.DragEvent) => {
      e.preventDefault();
      setDragOver(false);
      handleFiles(e.dataTransfer.files);
    },
    [handleFiles],
  );

  const handleDelete = async (docId: string) => {
    try {
      await ragApi.deleteDocument(store.id, docId);
      addToast('Document removed', 'success');
      onRefresh();
    } catch (err) {
      addToast((err as Error).message, 'error');
    }
  };

  return (
    <div className="space-y-6">
      {canBuild && (
        <div>
          <h3 className="text-lg font-semibold text-spotify-white mb-2">Upload Documents</h3>
          <p className="text-sm text-spotify-silver mb-4">
            Choose or drop PDFs, Markdown files, or CSVs to build your knowledge graph.
          </p>

          <label
            onDragOver={(e) => { e.preventDefault(); setDragOver(true); }}
            onDragLeave={() => setDragOver(false)}
            onDrop={handleDrop}
            className={`relative block border-2 border-dashed rounded-xl p-10 text-center transition-colors cursor-pointer ${
              dragOver
                ? 'border-spotify-green bg-spotify-green/5'
                : 'border-spotify-gray hover:border-spotify-line'
            } has-[:focus-visible]:ring-2 has-[:focus-visible]:ring-spotify-green`}
          >
            {uploading ? (
              <div className="flex flex-col items-center gap-2">
                <Loader2 className="animate-spin text-spotify-green" size={32} />
                <p className="text-sm text-spotify-silver">Uploading...</p>
              </div>
            ) : (
              <div className="flex flex-col items-center gap-2">
                <Upload size={32} className="text-spotify-lightgray" />
                <p className="text-spotify-silver">
                  Drop files here or <span className="text-spotify-green">browse</span>
                </p>
                <p className="text-xs text-spotify-lightgray">
                  Supported: PDF, Word, Excel, PowerPoint, CSV, Markdown, Images (max 50 MB)
                </p>
              </div>
            )}
            {/* Not `hidden`: the keyboard and a screen reader use it. */}
            <input
              type="file"
              multiple
              accept=".pdf,.md,.csv,.txt,.xlsx,.xls,.pptx,.ppt,.docx,.doc,.jpeg,.jpg,.png,.gif,.webp"
              className="sr-only"
              onChange={async (e) => {
                const input = e.target;
                await handleFiles(input.files);
                input.value = ''; // the same file can be chosen again
              }}
            />
          </label>
          <p role="status" className="sr-only">{uploading ? 'The files are being uploaded.' : ''}</p>
        </div>
      )}

      <div>
        <h3 className="text-lg font-semibold text-spotify-white mb-4">
          Documents ({store.documents.length})
        </h3>

        {store.documents.length === 0 ? (
          <p className="text-spotify-silver text-sm">No documents uploaded yet.</p>
        ) : (
          <div className="space-y-2">
            {store.documents.map((doc) => (
              <div
                key={doc.id}
                className="flex items-center justify-between bg-spotify-gray/30 rounded-lg px-4 py-3"
              >
                <div className="flex items-center gap-3">
                  {DOC_STATUS_ICON[doc.status] || DOC_STATUS_ICON.uploaded}
                  <div>
                    <p className="text-sm text-spotify-white font-medium">{doc.filename}</p>
                    <p className="text-xs text-spotify-lightgray">
                      {doc.file_size ? `${(doc.file_size / 1024).toFixed(1)} KB` : ''}{' '}
                      {doc.chunk_count > 0 && `· ${doc.chunk_count} chunks`}{' '}
                      · {doc.status}
                    </p>
                  </div>
                </div>
                {canBuild && (
                  <Button size="sm" variant="ghost" aria-label={`Delete ${doc.filename}`} onClick={() => handleDelete(doc.id)}>
                    <Trash2 size={12} />
                  </Button>
                )}
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
