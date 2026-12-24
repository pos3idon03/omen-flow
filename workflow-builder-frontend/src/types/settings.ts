export interface SystemSettingsResponse {
  id: string;
  primary_llm_config_id: string | null;
  secondary_llm_config_id: string | null;
  tertiary_llm_config_id: string | null;
  primary_embedding_config_id: string | null;
  secondary_embedding_config_id: string | null;
  primary_ocr_llm_config_id: string | null;
  secondary_ocr_llm_config_id: string | null;
  primary_decision_config_id: string | null;
  secondary_decision_config_id: string | null;
  decision_confidence_threshold: number;
  soul_north_star: string | null;
  soul_entity_profile: string | null;
  soul_voice_tone_style: string | null;
  soul_operational_logic: string | null;
  soul_cultural_values: string | null;
  created_at: string | null;
  updated_at: string | null;
}

export interface UpdateSystemSettingsRequest {
  primary_llm_config_id?: string | null;
  secondary_llm_config_id?: string | null;
  tertiary_llm_config_id?: string | null;
  primary_embedding_config_id?: string | null;
  secondary_embedding_config_id?: string | null;
  primary_ocr_llm_config_id?: string | null;
  secondary_ocr_llm_config_id?: string | null;
  primary_decision_config_id?: string | null;
  secondary_decision_config_id?: string | null;
  decision_confidence_threshold?: number;
  soul_north_star?: string | null;
  soul_entity_profile?: string | null;
  soul_voice_tone_style?: string | null;
  soul_operational_logic?: string | null;
  soul_cultural_values?: string | null;
}

export type SoulKey =
  | 'soul_north_star' | 'soul_entity_profile' | 'soul_voice_tone_style' | 'soul_operational_logic' | 'soul_cultural_values';

/** The texts of the sections, "" when empty. */
export type SoulFields = Record<SoulKey, string>;

export interface SoulDraftRequest {
  /** Oldest first. The last one is of the person. */
  messages: { role: 'user' | 'assistant'; content: string }[];
  /** What stands in the form, saved or not. */
  fields: SoulFields;
  /** The texts of the agent that still wait for an approval. */
  proposed: Partial<SoulFields>;
}

export interface SoulDraft {
  say: string;
  /** The complete new texts of the sections that the agent would change. Null: a question or an answer. */
  fields: Partial<SoulFields> | null;
}
