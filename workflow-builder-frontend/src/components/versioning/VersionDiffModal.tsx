import { useEffect, useState } from 'react';
import { useCanBuild } from '../../hooks/useRole';
import { Loader2, RotateCcw } from 'lucide-react';
import Modal from '../shared/Modal';
import Button from '../shared/Button';
import { getVersion, getVersionDiff, revertVersion } from '../../api/versions';
import type { EntityType } from '../../api/versions';
import { useUIStore } from '../../stores/uiStore';
import type { VersionSummary, VersionDetail, DiffResponse } from '../../types/version';

type Tab = 'diff' | 'snapshot';

interface Props {
  open: boolean;
  onClose: () => void;
  entityType: EntityType;
  entityId: string;
  version: VersionSummary | null;
  onReverted?: () => void;
  /** Only to compare. */
  readOnly?: boolean;
}

function DiffLine({ line }: { line: string }) {
  let cls = 'text-ink-muted';
  if (line.startsWith('+') && !line.startsWith('+++')) cls = 'text-success bg-success-soft';
  else if (line.startsWith('-') && !line.startsWith('---')) cls = 'text-danger bg-danger-soft';
  else if (line.startsWith('@@')) cls = 'text-info';
  return <div className={`px-3 py-0.5 font-mono text-xs whitespace-pre-wrap ${cls}`}>{line}</div>;
}

export default function VersionDiffModal({ open, onClose, entityType, entityId, version, onReverted, readOnly = false }: Props) {
  const canBuild = useCanBuild();
  const addToast = useUIStore((s) => s.addToast);
  const [tab, setTab] = useState<Tab>('diff');
  const [diff, setDiff] = useState<DiffResponse | null>(null);
  const [detail, setDetail] = useState<VersionDetail | null>(null);
  const [loading, setLoading] = useState(false);
  const [reverting, setReverting] = useState(false);

  useEffect(() => {
    if (!open || !version) return;
    setLoading(true);
    setDiff(null);
    setDetail(null);
    setTab('diff');

    Promise.all([
      getVersionDiff(entityType, entityId, version.sha),
      getVersion(entityType, entityId, version.sha),
    ])
      .then(([d, v]) => { setDiff(d); setDetail(v); })
      .catch(() => {})
      .finally(() => setLoading(false));
  }, [open, version, entityType, entityId]);

  const handleRevert = async () => {
    if (!version) return;
    setReverting(true);
    try {
      await revertVersion(entityType, entityId, version.sha, `Reverted to ${version.short_sha}`);
      onReverted?.();
      onClose();
    } catch (err) {
      addToast((err as Error).message, 'error');
    } finally {
      setReverting(false);
    }
  };

  const title = version ? `Version ${version.short_sha}` : 'Version Detail';

  return (
    <Modal open={open} onClose={onClose} title={title} size="large">
      {loading ? (
        <div className="flex items-center justify-center h-64">
          <Loader2 className="animate-spin text-accent-ink" size={28} />
        </div>
      ) : (
        <div className="flex flex-col gap-4 min-h-0 flex-1">
          {/* Tab bar */}
          <div className="flex gap-2 shrink-0">
            <button
              onClick={() => setTab('diff')}
              className={`px-3 py-1.5 rounded-md text-xs font-medium transition-colors ${
                tab === 'diff'
                  ? 'bg-accent-soft text-accent-ink border border-accent/40'
                  : 'text-ink-muted hover:text-ink bg-surface-sunken'
              }`}
            >
              Diff
            </button>
            <button
              onClick={() => setTab('snapshot')}
              className={`px-3 py-1.5 rounded-md text-xs font-medium transition-colors ${
                tab === 'snapshot'
                  ? 'bg-accent-soft text-accent-ink border border-accent/40'
                  : 'text-ink-muted hover:text-ink bg-surface-sunken'
              }`}
            >
              Snapshot
            </button>
          </div>

          {/* Content */}
          <div className="flex-1 overflow-y-auto border border-line rounded-lg bg-canvas">
            {tab === 'diff' && diff && (
              diff.diff.trim() ? (
                <div className="py-2">
                  {diff.diff.split('\n').map((line, i) => (
                    <DiffLine key={i} line={line} />
                  ))}
                </div>
              ) : (
                <p className="p-4 text-sm text-ink-subtle">No changes from current version.</p>
              )
            )}
            {tab === 'snapshot' && detail && (
              <pre className="p-4 text-xs text-ink-muted font-mono whitespace-pre-wrap">
                {JSON.stringify(detail.snapshot, null, 2)}
              </pre>
            )}
          </div>

          {/* Meta + actions */}
          {version && (
            <div className="flex items-center justify-between shrink-0 pt-2">
              <div className="text-xs text-ink-subtle">
                <span>{version.author ?? 'system'}</span>
                <span className="mx-2">&middot;</span>
                <span>{new Date(version.timestamp).toLocaleString()}</span>
                {version.message && (
                  <>
                    <span className="mx-2">&middot;</span>
                    <span className="text-ink-muted">{version.message}</span>
                  </>
                )}
              </div>
              {canBuild && !readOnly && (
                <Button
                  variant="secondary"
                  size="sm"
                  onClick={handleRevert}
                  disabled={reverting}
                >
                  {reverting
                    ? <><Loader2 size={12} className="animate-spin" /> Reverting...</>
                    : <><RotateCcw size={12} /> Revert to this version</>
                  }
                </Button>
              )}
            </div>
          )}
        </div>
      )}
    </Modal>
  );
}
