import { useEffect, useState, useCallback } from 'react';
import { useCanBuild } from '../../hooks/useRole';
import { Loader2, Eye, RotateCcw } from 'lucide-react';
import Modal from '../shared/Modal';
import Button from '../shared/Button';
import VersionDiffModal from './VersionDiffModal';
import { listVersions, revertVersion } from '../../api/versions';
import type { EntityType } from '../../api/versions';
import { useUIStore } from '../../stores/uiStore';
import type { VersionSummary } from '../../types/version';

interface Props {
  open: boolean;
  onClose: () => void;
  entityType: EntityType;
  entityId: string;
  entityName: string;
  onReverted?: () => void;
}

export default function VersionHistoryPanel({
  open,
  onClose,
  entityType,
  entityId,
  entityName,
  onReverted,
}: Props) {
  const canBuild = useCanBuild();
  const addToast = useUIStore((s) => s.addToast);
  const [versions, setVersions] = useState<VersionSummary[]>([]);
  const [loading, setLoading] = useState(false);
  const [diffVersion, setDiffVersion] = useState<VersionSummary | null>(null);
  const [revertingSha, setRevertingSha] = useState<string | null>(null);

  const load = useCallback(async () => {
    if (!open || !entityId) return;
    setLoading(true);
    try {
      const resp = await listVersions(entityType, entityId);
      setVersions(resp.versions);
    } catch {
      setVersions([]);
    } finally {
      setLoading(false);
    }
  }, [open, entityType, entityId]);

  useEffect(() => { load(); }, [load]);

  const handleRevert = async (v: VersionSummary) => {
    setRevertingSha(v.sha);
    try {
      await revertVersion(entityType, entityId, v.sha, `Reverted to ${v.short_sha}`);
      addToast('Reverted successfully', 'success');
      onReverted?.();
      await load();
    } catch (err) {
      addToast((err as Error).message, 'error');
    } finally {
      setRevertingSha(null);
    }
  };

  const handleDiffReverted = () => {
    onReverted?.();
    load();
    addToast('Reverted successfully', 'success');
  };

  const title = `Version History — ${entityName}`;

  return (
    <>
      <Modal open={open} onClose={onClose} title={title} size="wide">
        {loading ? (
          <div className="flex items-center justify-center h-48">
            <Loader2 className="animate-spin text-accent-ink" size={28} />
          </div>
        ) : versions.length === 0 ? (
          <div className="flex items-center justify-center h-48">
            <p className="text-ink-muted text-sm">No versions yet. The first change also keeps what was there before it.</p>
          </div>
        ) : (
          <div className="space-y-1">
            {versions.map((v, idx) => (
              <div
                key={v.sha}
                className="flex items-center gap-4 px-4 py-3 rounded-lg hover:bg-surface-sunken/60 transition-colors group"
              >
                {/* Timeline dot + line */}
                <div className="flex flex-col items-center shrink-0 w-4">
                  <div className={`w-2.5 h-2.5 rounded-full shrink-0 ${
                    idx === 0 ? 'bg-accent' : 'bg-line-strong'
                  }`} />
                  {idx < versions.length - 1 && (
                    <div className="w-px flex-1 bg-surface-sunken mt-1" />
                  )}
                </div>

                {/* Info */}
                <div className="flex-1 min-w-0">
                  <div className="flex items-baseline gap-2">
                    <span className="text-xs font-mono text-accent-ink">{v.short_sha}</span>
                    {idx === 0 && (
                      <span className="text-xs text-accent-ink font-semibold">current</span>
                    )}
                  </div>
                  <p className="text-sm text-ink truncate mt-0.5">
                    {v.message || 'No description'}
                  </p>
                  <div className="flex items-center gap-2 mt-1 text-xs text-ink-subtle">
                    <span>{v.author ?? 'system'}</span>
                    <span>&middot;</span>
                    <span>{new Date(v.timestamp).toLocaleString()}</span>
                  </div>
                </div>

                {/* Actions */}
                <div className="flex gap-2 shrink-0 opacity-0 group-hover:opacity-100 group-focus-within:opacity-100 transition-opacity">
                  <Button
                    size="sm"
                    variant="ghost"
                    onClick={() => setDiffVersion(v)}
                    title="View changes"
                  >
                    <Eye size={12} />
                  </Button>
                  {canBuild && idx > 0 && (
                    <Button
                      size="sm"
                      variant="ghost"
                      onClick={() => handleRevert(v)}
                      disabled={revertingSha === v.sha}
                      title="Revert to this version"
                    >
                      {revertingSha === v.sha
                        ? <Loader2 size={12} className="animate-spin" />
                        : <RotateCcw size={12} />
                      }
                    </Button>
                  )}
                </div>
              </div>
            ))}
          </div>
        )}
      </Modal>

      <VersionDiffModal
        open={!!diffVersion}
        onClose={() => setDiffVersion(null)}
        entityType={entityType}
        entityId={entityId}
        version={diffVersion}
        onReverted={handleDiffReverted}
      />
    </>
  );
}
