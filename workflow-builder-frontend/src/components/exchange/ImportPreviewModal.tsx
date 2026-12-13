import { useState } from 'react';
import Modal from '../shared/Modal';
import Button from '../shared/Button';
import SaveError from '../shared/SaveError';
import { Upload, Loader2, FileJson, Bot, GitBranch } from 'lucide-react';
import type { ExportBundleResponse } from '../../api/exchange';

interface Props {
  open: boolean;
  onClose: () => void;
  bundle: ExportBundleResponse | null;
  onConfirm: () => void;
  importing: boolean;
  error?: string;
}

export default function ImportPreviewModal({
  open,
  onClose,
  bundle,
  onConfirm,
  importing,
  error,
}: Props) {
  if (!bundle) return null;

  const wfCount = bundle.workflows.length;
  const agCount = bundle.agents.length;

  return (
    <Modal open={open} onClose={onClose} title="Import Preview" size="wide">
      <div className="flex flex-col gap-4">
        <div className="flex items-center gap-2 text-spotify-silver text-sm">
          <FileJson size={16} />
          <span>
            Schema v{bundle.schema_version}
            {bundle.source_instance && (
              <> &middot; from <span className="text-spotify-white">{bundle.source_instance}</span></>
            )}
          </span>
        </div>

        {wfCount > 0 && (
          <div>
            <h3 className="text-sm font-semibold text-spotify-white mb-2 flex items-center gap-1.5">
              <GitBranch size={14} className="text-spotify-green" />
              Workflows ({wfCount})
            </h3>
            <div className="space-y-1 max-h-40 overflow-y-auto">
              {bundle.workflows.map((wf) => (
                <div
                  key={wf.id}
                  className="text-xs bg-spotify-gray/30 rounded px-3 py-1.5 flex justify-between"
                >
                  <span className="text-spotify-white">{wf.name}</span>
                  <span className="text-spotify-lightgray">
                    {wf.nodes.length} nodes &middot; {wf.edges.length} edges
                  </span>
                </div>
              ))}
            </div>
          </div>
        )}

        {agCount > 0 && (
          <div>
            <h3 className="text-sm font-semibold text-spotify-white mb-2 flex items-center gap-1.5">
              <Bot size={14} className="text-spotify-green" />
              Agents ({agCount})
            </h3>
            <div className="space-y-1 max-h-40 overflow-y-auto">
              {bundle.agents.map((ag) => (
                <div
                  key={ag.id}
                  className="text-xs bg-spotify-gray/30 rounded px-3 py-1.5"
                >
                  <span className="text-spotify-white">{ag.name}</span>
                  {ag.description && (
                    <span className="text-spotify-lightgray ml-2">
                      &mdash; {ag.description}
                    </span>
                  )}
                </div>
              ))}
            </div>
          </div>
        )}

        <SaveError text={error} />

        <div className="flex justify-end gap-2 pt-2">
          <Button variant="secondary" onClick={onClose} disabled={importing}>
            Cancel
          </Button>
          <Button onClick={onConfirm} disabled={importing}>
            {importing ? (
              <Loader2 size={14} className="animate-spin" />
            ) : (
              <Upload size={14} />
            )}
            Import {wfCount + agCount} {wfCount + agCount === 1 ? 'item' : 'items'}
          </Button>
        </div>
      </div>
    </Modal>
  );
}
