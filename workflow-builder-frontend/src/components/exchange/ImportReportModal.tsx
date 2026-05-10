import Modal from '../shared/Modal';
import Button from '../shared/Button';
import { CheckCircle, AlertTriangle } from 'lucide-react';
import type { ImportBundleResponse } from '../../api/exchange';

interface Props {
  open: boolean;
  onClose: () => void;
  report: ImportBundleResponse | null;
}

export default function ImportReportModal({ open, onClose, report }: Props) {
  if (!report) return null;

  const totalCreated = report.workflows.length + report.agents.length;

  return (
    <Modal open={open} onClose={onClose} title="Import Complete" size="wide">
      <div className="flex flex-col gap-4">
        <div className="flex items-center gap-2 text-spotify-green">
          <CheckCircle size={20} />
          <span className="font-medium">
            {totalCreated} {totalCreated === 1 ? 'entity' : 'entities'} imported
          </span>
        </div>

        {report.workflows.length > 0 && (
          <div>
            <h3 className="text-sm font-semibold text-spotify-white mb-2">
              Workflows ({report.workflows.length})
            </h3>
            <div className="space-y-1">
              {report.workflows.map((wf) => (
                <div
                  key={wf.new_id}
                  className="text-xs text-spotify-silver flex justify-between items-center bg-spotify-gray/30 rounded px-3 py-1.5"
                >
                  <span className="text-spotify-white">{wf.name}</span>
                  <span className="text-spotify-lightgray font-mono text-[10px]">
                    {wf.new_id.slice(0, 8)}
                  </span>
                </div>
              ))}
            </div>
          </div>
        )}

        {report.agents.length > 0 && (
          <div>
            <h3 className="text-sm font-semibold text-spotify-white mb-2">
              Agents ({report.agents.length})
            </h3>
            <div className="space-y-1">
              {report.agents.map((ag) => (
                <div
                  key={ag.new_id}
                  className="text-xs text-spotify-silver flex justify-between items-center bg-spotify-gray/30 rounded px-3 py-1.5"
                >
                  <span className="text-spotify-white">{ag.name}</span>
                  <span className="text-spotify-lightgray font-mono text-[10px]">
                    {ag.new_id.slice(0, 8)}
                  </span>
                </div>
              ))}
            </div>
          </div>
        )}

        {report.warnings.length > 0 && (
          <div>
            <h3 className="text-sm font-semibold text-amber-400 mb-2 flex items-center gap-1.5">
              <AlertTriangle size={14} />
              Warnings ({report.warnings.length})
            </h3>
            <div className="space-y-1 max-h-48 overflow-y-auto">
              {report.warnings.map((w, i) => (
                <div
                  key={i}
                  className="text-xs bg-amber-500/10 border border-amber-500/20 rounded px-3 py-1.5"
                >
                  <span className="text-amber-300 font-medium">{w.entity_name}</span>
                  <span className="text-spotify-silver"> &middot; {w.field}</span>
                  <p className="text-spotify-silver mt-0.5">{w.message}</p>
                </div>
              ))}
            </div>
          </div>
        )}

        <div className="flex justify-end pt-2">
          <Button onClick={onClose}>Done</Button>
        </div>
      </div>
    </Modal>
  );
}
