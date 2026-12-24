import { useEffect, useState } from 'react';
import { Download, Loader2, Palette, Pencil, Trash2, Upload } from 'lucide-react';
import { usesOfTemplate } from '../../api/templates';
import { useCanBuild } from '../../hooks/useRole';
import { useTemplateStore } from '../../stores/templateStore';
import { useUIStore } from '../../stores/uiStore';
import type { Artifact, ArtifactCategory, ArtifactUses } from '../../types/template';
import { CATEGORIES, factsOf } from '../../utils/artifacts';
import { askFirst } from '../shared/askFirst';
import Button from '../shared/Button';
import ArtifactListState from './ArtifactListState';
import ArtifactModal, { type Editing } from './ArtifactModal';
import ArtifactPreview, { Swatches } from './ArtifactPreview';

const FILTERS: { value: ArtifactCategory | 'all'; plural: string }[] = [{ value: 'all', plural: 'All' }, ...CATEGORIES];

const named = (kind: string, names: string[]) =>
  names.length > 0 && `by the ${kind}${names.length === 1 ? '' : 's'} ${names.map((name) => `'${name}'`).join(', ')}`;
function usedBy({ agents, workflows }: ArtifactUses): string {
  const users = [named('agent', agents), named('workflow', workflows)].filter(Boolean);
  return users.length > 0 ? `Used ${users.join(' and ')}. They go on without it.` : 'No agent and no workflow uses it.';
}

/** Files, images, logos and palettes that are stored once for all agents and workflows. */
export default function ArtifactsSection() {
  const { templates, fetchTemplates, deleteTemplate } = useTemplateStore();
  const addToast = useUIStore((s) => s.addToast);
  const canBuild = useCanBuild();
  const [filter, setFilter] = useState<ArtifactCategory | 'all'>('all');
  const [editing, setEditing] = useState<Editing | null>(null);
  const [deletingId, setDeletingId] = useState<string | null>(null);

  useEffect(() => {
    void fetchTemplates();
  }, [fetchTemplates]);

  const remove = async ({ id, name }: Artifact) => {
    setDeletingId(id);
    try {
      const text = await usesOfTemplate(id).then(usedBy, () => 'It could not be checked which agents and workflows use it.');
      if (!await askFirst({ title: `Delete '${name}'?`, text, action: 'Delete', danger: true })) return;
      await deleteTemplate(id);
      addToast(`'${name}' deleted`, 'success');
    } catch (err) {
      addToast((err as Error).message, 'error');
    } finally {
      setDeletingId(null);
    }
  };

  const shown = filter === 'all' ? templates : templates.filter(({ category }) => category === filter);
  return (
    <section className="rounded-lg border border-line bg-surface p-6">
      <div className="mb-1 flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-lg font-semibold text-ink">Templates / Artifacts</h2>
        {canBuild && (
          <div className="flex flex-wrap gap-2">
            <Button size="sm" variant="secondary" onClick={() => setEditing('palette')}><Palette size={14} aria-hidden /> New color palette</Button>
            <Button size="sm" onClick={() => setEditing('file')}><Upload size={14} aria-hidden /> Upload</Button>
          </div>
        )}
      </div>
      <p className="mb-4 max-w-[75ch] text-sm text-ink-muted">
        Upload once, and use it in all agents and workflows: images, logos, color palettes and documents. The planners know
        them too.
      </p>

      <div role="group" aria-label="Category" className="mb-4 flex flex-wrap gap-2">
        {FILTERS.map(({ value, plural }) => (
          <button
            key={value}
            type="button"
            aria-pressed={filter === value}
            onClick={() => setFilter(value)}
            className={`rounded-md px-3 py-1 text-xs font-medium transition-colors ${
              filter === value ? 'bg-accent-soft text-accent-ink' : 'text-ink-muted hover:bg-surface-sunken hover:text-ink'}`}
          >
            {plural}
          </button>
        ))}
      </div>

      <ArtifactListState empty={`Nothing here yet.${canBuild ? ' Upload a file or make a color palette.' : ''}`} />
      {templates.length > 0 && shown.length === 0 && <p className="py-4 text-sm text-ink-muted">Nothing in this category yet.</p>}
      <ul className="space-y-2">
        {shown.map((artifact) => {
          const { id, name, category, description, tags, colors, signed_url } = artifact;
          const label = CATEGORIES.find(({ value }) => value === category)?.label ?? category;
          return (
            <li key={id} className="flex items-start gap-3 rounded-lg border border-line p-3">
              <ArtifactPreview artifact={artifact} />
              <div className="min-w-0 flex-1">
                <p className="break-words text-sm font-medium text-ink">{name}</p>
                <p className="text-xs text-ink-subtle">{label}, {factsOf(artifact)}</p>
                {description && <p className="mt-0.5 max-w-[75ch] break-words text-sm text-ink-muted">{description}</p>}
                {colors?.length > 0 && <Swatches colors={colors} />}
                {tags.length > 0 && <p className="mt-0.5 break-words text-xs text-ink-subtle">Tags: {tags.join(', ')}</p>}
              </div>
              <div className="flex shrink-0 items-center gap-1">
                {signed_url && (
                  <a href={signed_url} target="_blank" rel="noopener noreferrer" aria-label={`Download ${name}`} title="Download" className="btn btn-ghost btn-sm">
                    <Download size={14} aria-hidden />
                  </a>
                )}
                {canBuild && (
                  <>
                    <Button size="sm" variant="ghost" aria-label={`Edit ${name}`} title="Edit" onClick={() => setEditing(artifact)}>
                      <Pencil size={14} aria-hidden />
                    </Button>
                    <Button size="sm" variant="ghost" aria-label={`Delete ${name}`} title="Delete" disabled={deletingId === id} onClick={() => void remove(artifact)}>
                      {deletingId === id
                        ? <Loader2 size={14} aria-hidden className="animate-spin motion-reduce:animate-none" /> : <Trash2 size={14} aria-hidden />}
                    </Button>
                  </>
                )}
              </div>
            </li>
          );
        })}
      </ul>
      {editing && (
        <ArtifactModal editing={editing} onClose={() => setEditing(null)} onSaved={({ name }) => addToast(`'${name}' saved`, 'success')} />
      )}
    </section>
  );
}
