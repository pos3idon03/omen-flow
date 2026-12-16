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
