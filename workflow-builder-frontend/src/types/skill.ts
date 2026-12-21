/** A skill of the library: instructions for one kind of task, in the Agent Skills format (a SKILL.md). */
export type SkillSource = 'editor' | 'upload' | 'github';

export interface SkillSummary {
  id: string;
  name: string;
  description: string;
  source: SkillSource;
  source_url?: string | null;
  /** The tools that the skill names in its header (allowed-tools). */
  required_tools: string[];
  /** It holds code. The code is kept, and agents see it as text only. */
  has_scripts: boolean;
  created_at?: string | null;
  updated_at?: string | null;
}

export interface SkillResponse extends SkillSummary {
  body: string;
  header: Record<string, unknown>;
  files: Record<string, string>;
  /** What the builder should know, after a save. */
  warnings: string[];
}

export interface SkillListResponse {
  skills: SkillSummary[];
  total: number;
}

export interface CreateSkillRequest {
  name: string;
  description: string;
  body?: string;
}

export interface SkillDraft {
  name: string;
  description: string;
  body: string;
}

export interface UpdateSkillRequest {
  name?: string;
  description?: string;
  body?: string;
}

/** The key of an agent's config that holds the ids of its skills from the library. */
export const LIBRARY_SKILLS_KEY = 'library_skills';
