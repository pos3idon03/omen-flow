import { useEffect, useMemo, useState } from 'react';
import { Plus, Edit2, Trash2, Loader2, Download, Eye, History, Network } from 'lucide-react';
import { useCanBuild } from '../hooks/useRole';
import { useSkillStore } from '../stores/skillStore';
import { useUIStore } from '../stores/uiStore';
import TopBar from '../components/layout/TopBar';
import Button from '../components/shared/Button';
import SearchInput from '../components/shared/SearchInput';
import SortableHeader from '../components/shared/SortableHeader';
import AddSkillModal from '../components/skills/AddSkillModal';
import SkillEditorModal from '../components/skills/SkillEditorModal';
import VersionHistoryPanel from '../components/versioning/VersionHistoryPanel';
import UsedByModal from '../components/shared/UsedByModal';
import { namesOf, NOT_CHECKED, usedBy } from '../utils/usedBy';
import { useTableSort } from '../hooks/useTableSort';
import * as skillApi from '../api/skills';
import type { SkillResponse, SkillSummary } from '../types/skill';
import { askFirst } from '../components/shared/askFirst';

const SOURCE_LABELS: Record<SkillSummary['source'], string> = {
  editor: 'Editor',
  upload: 'Upload',
  github: 'GitHub',
};

function Source({ skill }: { skill: SkillSummary }) {
  const label = SOURCE_LABELS[skill.source] ?? skill.source;
  if (skill.source === 'github' && skill.source_url?.startsWith('https://github.com/')) {
    return (
      <a href={skill.source_url} target="_blank" rel="noopener noreferrer" className="text-accent-ink hover:underline">
        {label}
      </a>
    );
  }
  return <span>{label}</span>;
}

export default function SkillsPage() {
  const skills = useSkillStore((s) => s.skills);
  const loading = useSkillStore((s) => s.loading);
  const fetchSkills = useSkillStore((s) => s.fetchSkills);
  const keep = useSkillStore((s) => s.keep);
  const deleteSkill = useSkillStore((s) => s.deleteSkill);
  const addToast = useUIStore((s) => s.addToast);
  const canBuild = useCanBuild();

  const [search, setSearch] = useState('');
  const [adding, setAdding] = useState(false);
  const [usesOpen, setUsesOpen] = useState<SkillSummary | null>(null);
  const [historyOf, setHistoryOf] = useState<SkillSummary | null>(null);
  const [openId, setOpenId] = useState<string | null>(null);

  useEffect(() => {
    fetchSkills();
  }, [fetchSkills]);

  const filtered = useMemo(() => {
    const q = search.toLowerCase().trim();
    if (!q) return skills;
    return skills.filter((s) => s.name.toLowerCase().includes(q) || s.description.toLowerCase().includes(q));
  }, [skills, search]);

  const { sortedItems, sortKey, sortDirection, onSort } = useTableSort<SkillSummary>({
    items: filtered,
    defaultSortKey: 'name',
    defaultDirection: 'asc',
  });

  const saved = (message: string) => (skill: SkillResponse) => {
    keep(skill);
    addToast(message, 'success');
    for (const warning of skill.warnings) addToast(warning, 'info');
  };

  const handleDelete = async (skill: SkillSummary) => {
    const text = await skillApi.usesOfSkill(skill.id).then((uses) => usedBy(namesOf(uses), 'They go on without it.'), () => NOT_CHECKED);
    if (!await askFirst({ title: `Delete the skill "${skill.name}"?`, text, action: 'Delete', danger: true })) return;
    try {
      await deleteSkill(skill.id);
      addToast('Skill deleted', 'success');
    } catch (err) {
      addToast((err as Error).message, 'error');
    }
  };

  const handleExport = async (skill: SkillSummary) => {
    try {
      await skillApi.exportSkill(skill.id, skill.name);
    } catch (err) {
      addToast((err as Error).message, 'error');
    }
  };

  return (
    <>
      <TopBar title="Skills">
        {canBuild && <Button onClick={() => setAdding(true)}><Plus size={16} /> Add skill</Button>}
      </TopBar>

      <div className="flex-1 overflow-y-auto p-4 md:p-6">
        <p className="text-sm text-ink-muted mb-4 max-w-3xl">
          A skill is a set of instructions for one kind of task, in the SKILL.md format. Agents read a skill when
          their task calls for it, and the planner can give a step skills it needs. A skill gives no tools.
        </p>
        <div className="mb-4">
          <SearchInput value={search} onChange={setSearch} placeholder="Search skills..." />
        </div>

        {loading && skills.length === 0 && (
          <div className="flex items-center justify-center h-64">
            <Loader2 className="animate-spin text-accent-ink" size={32} />
          </div>
        )}

        {skills.length > 0 && (
          <div className="overflow-x-auto">
            <table className="table-cards w-full text-sm text-left">
              <thead>
                <tr className="border-b border-line text-ink-subtle text-xs">
                  <SortableHeader label="Name" sortKey="name" activeSortKey={sortKey} direction={sortDirection} onSort={onSort} />
                  <SortableHeader label="Description" sortKey="description" activeSortKey={sortKey} direction={sortDirection} onSort={onSort} />
                  <SortableHeader label="Source" sortKey="source" activeSortKey={sortKey} direction={sortDirection} onSort={onSort} />
                  <th className="py-3 px-4">Names tools</th>
                  <th className="py-3 px-4">Actions</th>
                </tr>
              </thead>
              <tbody>
                {sortedItems.map((s) => (
                  <tr key={s.id} className="border-b border-line hover:bg-surface-sunken/60 transition-colors">
                    <td className="py-3 px-4 text-ink font-medium font-mono">
                      {s.name}
                      {s.has_scripts && (
                        <span
                          className="ml-2 rounded bg-warning-soft px-1.5 py-0.5 font-sans text-xs font-semibold text-warning"
                          title="It holds scripts. They are kept as text, and agents do not run them."
                        >
                          Scripts
                        </span>
                      )}
                    </td>
                    <td className="py-3 px-4 text-ink-muted max-w-[360px]">
                      <span className="line-clamp-2">{s.description}</span>
                    </td>
                    <td className="py-3 px-4 text-ink-muted"><Source skill={s} /></td>
                    <td className="py-3 px-4">
                      <div className="flex flex-wrap gap-1 max-w-[220px]">
                        {s.required_tools.map((t) => (
                          <span key={t} className="rounded bg-surface-sunken px-1.5 py-0.5 font-mono text-xs text-ink-muted">{t}</span>
                        ))}
                      </div>
                    </td>
                    <td className="py-3 px-4">
                      <div className="flex gap-2">
                        {canBuild ? (
                          <Button size="sm" variant="ghost" onClick={() => setOpenId(s.id)} title="Edit skill"><Edit2 size={12} /></Button>
                        ) : (
                          <Button size="sm" variant="ghost" onClick={() => setOpenId(s.id)} title="View skill"><Eye size={12} /></Button>
                        )}
                        <Button size="sm" variant="ghost" onClick={() => setUsesOpen(s)} title="Used by"><Network size={12} /></Button>
                        <Button size="sm" variant="ghost" onClick={() => setHistoryOf(s)} title="Version history"><History size={12} /></Button>
                        <Button size="sm" variant="ghost" onClick={() => handleExport(s)} title="Export skill"><Download size={12} /></Button>
                        {canBuild && (
                          <Button size="sm" variant="ghost" onClick={() => handleDelete(s)} title="Delete skill"><Trash2 size={12} /></Button>
                        )}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {!loading && skills.length === 0 && (
          <div className="flex flex-col items-center justify-center h-64">
            <p className="text-ink-muted mb-4">No skills in the library yet.</p>
            {canBuild && <Button onClick={() => setAdding(true)}><Plus size={16} /> Add skill</Button>}
          </div>
        )}
      </div>

      {usesOpen && (
        <UsedByModal
          name={usesOpen.name}
          load={() => skillApi.usesOfSkill(usesOpen.id)}
          note="All of them read the skill as it is now: a change reaches them at once."
          onClose={() => setUsesOpen(null)}
        />
      )}

      {historyOf && (
        <VersionHistoryPanel
          open
          onClose={() => setHistoryOf(null)}
          entityType="skill"
          entityId={historyOf.id}
          entityName={historyOf.name}
          onReverted={fetchSkills}
        />
      )}

      <AddSkillModal open={adding} onClose={() => setAdding(false)} onAdded={saved('Skill added')} />
      <SkillEditorModal
        skillId={openId}
        readOnly={!canBuild}
        onClose={() => setOpenId(null)}
        onSaved={saved('Skill updated')}
      />
    </>
  );
}
