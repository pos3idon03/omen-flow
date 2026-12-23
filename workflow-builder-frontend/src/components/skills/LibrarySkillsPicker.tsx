import { useEffect } from 'react';
import { Sparkles } from 'lucide-react';
import { useSkillStore } from '../../stores/skillStore';

interface LibrarySkillsPickerProps {
  /** The ids saved in the agent's config. Anything else is taken as none. */
  value: unknown;
  onChange: (ids: string[]) => void;
}

/**
 * Chooses the skills of the library that an agent may read. Ids of skills that were deleted stay as they are:
 * the server skips them, and taking them away here, unseen, would be a change nobody asked for.
 */
export default function LibrarySkillsPicker({ value, onChange }: LibrarySkillsPickerProps) {
  const skills = useSkillStore((s) => s.skills);
  const fetchSkills = useSkillStore((s) => s.fetchSkills);
  const chosen = Array.isArray(value) ? value.filter((v): v is string => typeof v === 'string') : [];

  useEffect(() => {
    fetchSkills();
  }, [fetchSkills]);

  const toggle = (id: string) =>
    onChange(chosen.includes(id) ? chosen.filter((c) => c !== id) : [...chosen, id]);

  return (
    <div className="space-y-2 pt-2">
      <div className="flex items-center gap-2">
        <Sparkles size={14} className="text-ink-muted" />
        <p className="text-sm text-ink-muted">Skills from the library</p>
      </div>
      <p className="text-xs text-ink-subtle">
        The agent sees each skill's name and description, and reads the whole skill when its task calls for it.
        A skill gives no tools: select the tools it names above.
      </p>
      {skills.length === 0 ? (
        <p className="text-sm text-ink-subtle">
          No skills in the library yet. Add them on the{' '}
          {/* A new tab, so that what is typed in this form is not lost. */}
          <a href="/skills" target="_blank" rel="noopener noreferrer" className="text-accent-ink hover:underline">Skills page</a>.
        </p>
      ) : (
        <div className="rounded-lg border border-line">
          {skills.map((s) => (
            <label
              key={s.id}
              className="flex items-start gap-3 px-4 py-2 border-t first:border-t-0 border-line hover:bg-surface-sunken/60 cursor-pointer"
            >
              <input
                type="checkbox"
                checked={chosen.includes(s.id)}
                onChange={() => toggle(s.id)}
                className="accent-accent mt-1"
              />
              <span className="min-w-0 flex-1">
                <span className="block text-sm text-ink font-mono">{s.name}</span>
                <span className="block text-xs text-ink-muted line-clamp-2">{s.description}</span>
                {s.required_tools.length > 0 && (
                  <span className="block text-xs text-ink-subtle mt-0.5">
                    Names tools: {s.required_tools.join(', ')}
                  </span>
                )}
              </span>
            </label>
          ))}
        </div>
      )}
    </div>
  );
}
