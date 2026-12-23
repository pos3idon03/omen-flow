import { Link } from 'react-router-dom';
import Modal from '../shared/Modal';
import Button from '../shared/Button';
import { CheckCircle, AlertTriangle } from 'lucide-react';
import type { ImportBundleResponse } from '../../api/exchange';

interface Props {
  open: boolean;
  onClose: () => void;
  report: ImportBundleResponse | null;
  /** Offers to open the first workflow in the editor. */
  canOpen?: boolean;
}

export default function ImportReportModal({ open, onClose, report, canOpen }: Props) {
  if (!report) return null;

  const toOpen = canOpen ? report.workflows[0] : undefined;
  const totalCreated = report.workflows.length + report.agents.length;

  return (
    <Modal open={open} onClose={onClose} title="Import Complete" size="wide">
      <div className="flex flex-col gap-4">
        <div className="flex items-center gap-2 text-accent-ink">
          <CheckCircle size={20} />
          <span className="font-medium">
            {totalCreated} {totalCreated === 1 ? 'entity' : 'entities'} imported
          </span>
        </div>

        {report.workflows.length > 0 && (
          <div>
            <h3 className="text-sm font-semibold text-ink mb-2">
              Workflows ({report.workflows.length})
            </h3>
            <div className="space-y-1">
              {report.workflows.map((wf) => (
                <div
                  key={wf.new_id}
                  className="text-xs text-ink-muted flex justify-between items-center bg-surface-sunken/60 rounded px-3 py-1.5"
                >
                  <span className="text-ink">{wf.name}</span>
                  <span className="text-ink-subtle font-mono text-xs">
                    {wf.new_id.slice(0, 8)}
                  </span>
                </div>
              ))}
            </div>
          </div>
        )}

        {report.agents.length > 0 && (
          <div>
            <h3 className="text-sm font-semibold text-ink mb-2">
              Agents ({report.agents.length})
            </h3>
            <div className="space-y-1">
              {report.agents.map((ag) => (
                <div
                  key={ag.new_id}
                  className="text-xs text-ink-muted flex justify-between items-center bg-surface-sunken/60 rounded px-3 py-1.5"
                >
                  <span className="text-ink">{ag.name}</span>
                  <span className="text-ink-subtle font-mono text-xs">
                    {ag.new_id.slice(0, 8)}
                  </span>
                </div>
              ))}
            </div>
          </div>
        )}

        {report.warnings.length > 0 && (
          <div>
            <h3 className="text-sm font-semibold text-warning mb-2 flex items-center gap-1.5">
              <AlertTriangle size={14} />
              Warnings ({report.warnings.length})
            </h3>
            <div className="space-y-1 max-h-48 overflow-y-auto">
              {report.warnings.map((w, i) => (
                <div
                  key={i}
                  className="text-xs bg-warning-soft border border-warning/40 rounded px-3 py-1.5"
                >
                  <span className="text-warning font-medium">{w.entity_name}</span>
                  <span className="text-ink-muted"> &middot; {w.field}</span>
                  <p className="text-ink-muted mt-0.5">{w.message}</p>
                </div>
              ))}
            </div>
          </div>
        )}

        <div className="flex justify-end gap-2 pt-2">
          <Button variant={toOpen ? 'secondary' : 'primary'} onClick={onClose}>Done</Button>
          {toOpen && <Link to={`/workflows/${toOpen.new_id}`} className="btn btn-primary btn-md">Open in the editor</Link>}
        </div>
      </div>
    </Modal>
  );
}
