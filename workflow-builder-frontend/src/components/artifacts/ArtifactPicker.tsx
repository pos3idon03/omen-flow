import { useEffect, useRef, useState } from 'react';
import { Palette, Upload } from 'lucide-react';
import { useCanBuild } from '../../hooks/useRole';
import { useLLMStore } from '../../stores/llmStore';
import { useTemplateStore } from '../../stores/templateStore';
import type { InlineLLMConfig } from '../../types/node';
import type { Artifact, LogoPlacement } from '../../types/template';
import type { PIIGuardConfig } from '../../types/workflow';
import { CATEGORIES, DEFAULT_PLACEMENT, factsOf, fitsSearch } from '../../utils/artifacts';
import { mediaMadeBy } from '../../utils/mediaModels';
import Button from '../shared/Button';
import SearchInput from '../shared/SearchInput';
import Select from '../shared/Select';
import ArtifactListState from './ArtifactListState';
import ArtifactModal, { type Editing } from './ArtifactModal';
import ArtifactPreview, { Swatches } from './ArtifactPreview';

/** With more than this the list can be searched. */
const MANY = 8;
const WHAT_HAPPENS = {
  image: 'This agent makes images. The images you choose go to the provider of the model as references, if the model takes them. '
    + 'Colors go along as codes. The app puts the logo onto the finished image; the logo is not sent.',
  video: 'This agent makes videos. One chosen image is the first frame, if the model takes one. Colors go along as codes. '
    + 'A logo is not used in videos.',
  text: 'This agent writes. It gets the documents and the codes of the colors. '
    + 'It does not see the images themselves, only their name, size and description.',
};
const POSITIONS: { value: LogoPlacement['position']; label: string }[] = [
  { value: 'top_left', label: 'Top left' }, { value: 'top_right', label: 'Top right' },
  { value: 'bottom_left', label: 'Bottom left' }, { value: 'bottom_right', label: 'Bottom right' },
];
const SIZES: { value: LogoPlacement['size']; label: string }[] = [
  { value: 'small', label: 'Small' }, { value: 'medium', label: 'Medium' }, { value: 'large', label: 'Large' },
];

interface ArtifactPickerProps {
  /** Of an agent, or of a step that is one. */
  config: Record<string, unknown>;
  onConfigChange: (config: Record<string, unknown>) => void;
}

/** The artifacts that an agent uses. New ones are stored for everybody and chosen at once. */
export default function ArtifactPicker({ config, onConfigChange }: ArtifactPickerProps) {
  const { templates, loading, error, fetchTemplates } = useTemplateStore();
  const configs = useLLMStore((s) => s.configs);
  const fetchConfigs = useLLMStore((s) => s.fetchConfigs);
  const canBuild = useCanBuild();
  const [search, setSearch] = useState('');
  const [editing, setEditing] = useState<Editing | null>(null);
  const [replaced, setReplaced] = useState('');
  const [hasAsked, setAsked] = useState(false);
  // An upload takes a while: it must not bring back what the agent was before it.
  const latest = useRef(config);
  latest.current = config;

  useEffect(() => {
    void (async () => {
      await fetchTemplates();
      setAsked(true);
    })();
    void fetchConfigs();
  }, [fetchTemplates, fetchConfigs]);

  const chosen = (config.template_ids as string[] | undefined) ?? [];
  // Deleted since. Not known while there is no list.
  const gone = hasAsked && !loading && !error ? chosen.filter((id) => !templates.some((own) => own.id === id)) : [];
  const change = (to: Record<string, unknown>) => {
    const ids = (to.template_ids as string[] | undefined) ?? [];
    onConfigChange(gone.length > 0 ? { ...to, template_ids: ids.filter((id) => !gone.includes(id)) } : to);
  };
  const makes = mediaMadeBy(config.llm_config as InlineLLMConfig | undefined, configs);
  const hasLogo = templates.some(({ id, category }) => category === 'logo' && chosen.includes(id));
  const hasImage = templates.some(({ id, category }) => category === 'image' && chosen.includes(id));
  const guard = config.pii_guard_config as Partial<PIIGuardConfig> | undefined;
  const holdsBackImages = !!guard?.enabled && guard.apply_to_input !== false && !!guard.hold_back_images;
  const placement = { ...DEFAULT_PLACEMENT, ...(config.logo_placement as Partial<LogoPlacement> | undefined) };

  const add = ({ id, category, name }: Artifact) => {
    const now = (latest.current.template_ids as string[] | undefined) ?? [];
    const others = category === 'logo' ? templates.filter((own) => own.category === 'logo' && own.id !== id && now.includes(own.id)) : [];
    setReplaced(others.length > 0 ? `An agent has one logo: '${name}' takes the place of '${others[0].name}'.` : '');
    change({ ...latest.current, template_ids: [...now.filter((own) => own !== id && !others.some((other) => other.id === own)), id] });
  };
  const remove = ({ id, category }: Artifact) => {
    setReplaced('');
    const { logo_placement, ...rest } = config;
    const keepsPlace = category !== 'logo' && logo_placement !== undefined;
    change({ ...rest, ...(keepsPlace && { logo_placement }), template_ids: chosen.filter((own) => own !== id) });
  };

  const isMany = templates.length > MANY;
  const found = isMany ? templates.filter((artifact) => fitsSearch(artifact, search)) : templates;
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="max-w-[75ch] flex-1 basis-72 space-y-1.5 text-sm text-ink-muted">
          <p>{WHAT_HAPPENS[makes ?? 'text']}</p>
          {makes && hasImage && (
            <p className="text-ink">
              {holdsBackImages
                ? "'Hold back images' is on in the guard for personal data, so the images are not sent to the model."
                : 'The price shown for the model does not include what the provider asks for the images it goes by.'}
            </p>
          )}
        </div>
        {canBuild && (
          <div className="flex flex-wrap gap-2">
            <Button type="button" size="sm" variant="secondary" onClick={() => setEditing('file')}><Upload size={14} aria-hidden /> Upload new</Button>
            <Button type="button" size="sm" variant="secondary" onClick={() => setEditing('palette')}><Palette size={14} aria-hidden /> New color palette</Button>
          </div>
        )}
      </div>

      {gone.length > 0 && (
        <p role="status" className="text-sm text-ink">
          {gone.length === 1 ? 'A chosen artifact is no longer there.' : `${gone.length} chosen artifacts are no longer there.`}
          {canBuild && ` Your next change here removes ${gone.length === 1 ? 'it' : 'them'} from the agent.`}
        </p>
      )}

      {makes === 'image' && hasLogo && (
        <div className="flex flex-wrap gap-3 rounded-md border border-line bg-surface-sunken p-3">
          <div className="w-44">
            <Select
              label="Position of the logo"
              value={placement.position}
              disabled={!canBuild}
              onChange={(e) => change({ ...config, logo_placement: { ...placement, position: e.target.value } })}
              options={POSITIONS}
            />
          </div>
          <div className="w-44">
            <Select
              label="Size of the logo"
              value={placement.size}
              disabled={!canBuild}
              onChange={(e) => change({ ...config, logo_placement: { ...placement, size: e.target.value } })}
              options={SIZES}
            />
          </div>
        </div>
      )}

      <ArtifactListState empty={`Nothing here yet.${canBuild ? ' Upload a file or make a color palette: it is stored for all agents.' : ''}`} />
      {isMany && <SearchInput value={search} onChange={setSearch} placeholder="Search by name, description or tag" />}
      {isMany && found.length === 0 && <p className="text-sm text-ink-muted">Nothing fits this search.</p>}
      {CATEGORIES.map(({ value, plural }) => {
        const own = found.filter(({ category }) => category === value);
        return own.length > 0 && (
          <fieldset key={value} className="min-w-0">
            <legend className="mb-1.5 text-sm font-semibold text-ink">{plural}</legend>
            {value === 'logo' && <p role="status" className="mb-1.5 text-sm text-ink empty:hidden">{replaced}</p>}
            <div className="grid gap-2 md:grid-cols-2">
              {own.map((artifact) => {
                const isChosen = chosen.includes(artifact.id);
                return (
                  <label
                    key={artifact.id}
                    className={`flex min-w-0 items-start gap-3 rounded-lg border p-2 ${canBuild ? 'cursor-pointer' : ''} ${
                      isChosen ? 'border-accent bg-accent-soft' : 'border-line hover:bg-surface-sunken'}`}
                  >
                    <input
                      type="checkbox"
                      checked={isChosen}
                      disabled={!canBuild}
                      onChange={() => (isChosen ? remove(artifact) : add(artifact))}
                      className="mt-1 h-4 w-4 shrink-0 accent-accent"
                    />
                    <ArtifactPreview artifact={artifact} />
                    <span className="min-w-0 flex-1">
                      <span className="block break-words text-sm font-medium text-ink">{artifact.name}</span>
                      <span className="block text-xs text-ink-muted">{factsOf(artifact)}</span>
                      {artifact.description && (
                        <span title={artifact.description} className="line-clamp-2 break-words text-xs text-ink-muted">{artifact.description}</span>
                      )}
                      {artifact.colors?.length > 0 && <Swatches colors={artifact.colors} />}
                    </span>
                  </label>
                );
              })}
            </div>
          </fieldset>
        );
      })}
      {editing && <ArtifactModal editing={editing} onClose={() => setEditing(null)} onSaved={(artifact) => { setSearch(''); add(artifact); }} />}
    </div>
  );
}
