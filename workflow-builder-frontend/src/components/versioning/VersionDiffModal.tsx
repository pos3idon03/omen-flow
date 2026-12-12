import { useEffect, useState } from 'react';
import { useCanBuild } from '../../hooks/useRole';
import { Loader2, RotateCcw } from 'lucide-react';
import Modal from '../shared/Modal';
import Button from '../shared/Button';
import { getVersion, getVersionDiff, revertVersion } from '../../api/versions';
import type { VersionSummary, VersionDetail, DiffResponse } from '../../types/version';

type Tab = 'diff' | 'snapshot';

interface Props {
  open: boolean;
  onClose: () => void;
  entityType: 'prompt' | 'tool';
  entityId: string;
  version: VersionSummary | null;
  onReverted?: () => void;
}

function DiffLine({ line }: { line: string }) {
  let cls = 'text-spotify-silver';
  if (line.startsWith('+') && !line.startsWith('+++')) cls = 'text-green-400 bg-green-900/20';
  else if (line.startsWith('-') && !line.startsWith('---')) cls = 'text-red-400 bg-red-900/20';
  else if (line.startsWith('@@')) cls = 'text-blue-400';
  return <div className={`px-3 py-0.5 font-mono text-xs whitespace-pre-wrap ${cls}`}>{line}</div>;
}

export default function VersionDiffModal({ open, onClose, entityType, entityId, version, onReverted }: Props) {
  const canBuild = useCanBuild();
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
    } catch {
      /* toast handled upstream */
    } finally {
      setReverting(false);
    }
  };

  const title = version ? `Version ${version.short_sha}` : 'Version Detail';

  return (
    <Modal open={open} onClose={onClose} title={title} size="large">
      {loading ? (
        <div className="flex items-center justify-center h-64">
          <Loader2 className="animate-spin text-spotify-green" size={28} />
        </div>
      ) : (
        <div className="flex flex-col gap-4 min-h-0 flex-1">
          {/* Tab bar */}
          <div className="flex gap-2 shrink-0">
            <button
              onClick={() => setTab('diff')}
              className={`px-3 py-1.5 rounded-full text-xs font-medium transition-colors ${
                tab === 'diff'
                  ? 'bg-spotify-green/15 text-spotify-green border border-spotify-green/30'
                  : 'text-spotify-silver hover:text-spotify-white bg-spotify-gray/50'
              }`}
            >
              Diff
            </button>
            <button
              onClick={() => setTab('snapshot')}
              className={`px-3 py-1.5 rounded-full text-xs font-medium transition-colors ${
                tab === 'snapshot'
                  ? 'bg-spotify-green/15 text-spotify-green border border-spotify-green/30'
                  : 'text-spotify-silver hover:text-spotify-white bg-spotify-gray/50'
              }`}
            >
              Snapshot
            </button>
          </div>

          {/* Content */}
          <div className="flex-1 overflow-y-auto border border-spotify-gray rounded-lg bg-spotify-black/40">
            {tab === 'diff' && diff && (
              diff.diff.trim() ? (
                <div className="py-2">
                  {diff.diff.split('\n').map((line, i) => (
                    <DiffLine key={i} line={line} />
                  ))}
                </div>
              ) : (
                <p className="p-4 text-sm text-spotify-lightgray">No changes from current version.</p>
              )
            )}
            {tab === 'snapshot' && detail && (
              <pre className="p-4 text-xs text-spotify-silver font-mono whitespace-pre-wrap">
                {JSON.stringify(detail.snapshot, null, 2)}
              </pre>
            )}
          </div>

          {/* Meta + actions */}
          {version && (
            <div className="flex items-center justify-between shrink-0 pt-2">
              <div className="text-xs text-spotify-lightgray">
                <span>{version.author ?? 'system'}</span>
                <span className="mx-2">&middot;</span>
                <span>{new Date(version.timestamp).toLocaleString()}</span>
                {version.message && (
                  <>
                    <span className="mx-2">&middot;</span>
                    <span className="text-spotify-silver">{version.message}</span>
                  </>
                )}
              </div>
              {canBuild && (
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
