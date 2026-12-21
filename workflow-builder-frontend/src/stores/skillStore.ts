import { create } from 'zustand';
import type { SkillResponse, SkillSummary } from '../types/skill';
import * as skillApi from '../api/skills';

interface SkillStore {
  skills: SkillSummary[];
  loading: boolean;
  error: string | null;

  fetchSkills: () => Promise<void>;
  /** Keeps a skill that was just saved, whichever way it came. */
  keep: (skill: SkillResponse) => void;
  deleteSkill: (id: string) => Promise<void>;
}

/** A saved skill without what the list does not hold. */
function summaryOf({ body: _b, header: _h, files: _f, warnings: _w, ...summary }: SkillResponse): SkillSummary {
  return summary;
}

export const useSkillStore = create<SkillStore>((set, get) => ({
  skills: [],
  loading: false,
  error: null,

  fetchSkills: async () => {
    set({ loading: true, error: null });
    try {
      const resp = await skillApi.listSkills();
      set({ skills: resp.skills, loading: false });
    } catch (err) {
      set({ error: (err as Error).message, loading: false });
    }
  },

  keep: (skill) => {
    const summary = summaryOf(skill);
    const others = get().skills.filter((s) => s.id !== skill.id);
    set({ skills: [summary, ...others] });
  },

  deleteSkill: async (id) => {
    await skillApi.deleteSkill(id);
    set({ skills: get().skills.filter((s) => s.id !== id) });
  },
}));
