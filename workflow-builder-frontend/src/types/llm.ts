export type LLMStatus = 'beta' | 'production' | 'deprecated' | 'open_source';

export type LLMType =
  | 'read_only'
  | 'embedding'
  | 'audio'
  | 'video'
  | 'code'
  | 'reasoning'
  | 'action'
  | 'vision'
  | 'image_generation'
  | 'ocr'
  | 'decision';

/** Single source of truth for admin type dropdowns (value = API enum). */
export const LLM_TYPE_OPTIONS: { value: LLMType; label: string }[] = [
  { value: 'read_only', label: 'Chat / general' },
  { value: 'reasoning', label: 'Reasoning' },
  { value: 'embedding', label: 'Embedding' },
  { value: 'vision', label: 'Vision / multimodal' },
  { value: 'image_generation', label: 'Image generation' },
  { value: 'audio', label: 'Audio / speech' },
  { value: 'video', label: 'Video' },
  { value: 'code', label: 'Code' },
  { value: 'action', label: 'Agent / tools' },
  { value: 'ocr', label: 'OCR / document extraction' },
  { value: 'decision', label: 'Decision (Jev / System One)' },
];

const NON_CHAT_TYPES = new Set<LLMType>(['embedding', 'image_generation', 'video', 'ocr', 'audio', 'decision']);

/** Whether a model of this type can chat. The server draws the same line (settings_manager.NON_CHAT_TYPES). */
export const isChatType = (type: LLMType) => !NON_CHAT_TYPES.has(type);

export const LLM_STATUS_OPTIONS: { value: LLMStatus; label: string }[] = [
  { value: 'production', label: 'Production' },
  { value: 'beta', label: 'Beta' },
  { value: 'deprecated', label: 'Deprecated' },
  { value: 'open_source', label: 'Open source' },
];

export interface LLMConfigResponse {
  id: string;
  vendor_name: string;
  name: string;
  type: LLMType;
  status: LLMStatus;
  max_tokens: number;
  temperature: number;
  has_api_key: boolean;
  base_url?: string | null;
  notes?: string | null;
}

export interface CreateLLMConfigRequest {
  vendor_name: string;
  name: string;
  type: LLMType;
  status: LLMStatus;
  api_key?: string | null;
  base_url?: string | null;
  notes?: string | null;
  /** Left out for an image or video model, which has neither. */
  max_tokens?: number;
  temperature?: number;
  copy_credentials_from_config_id?: string | null;
}

export interface UpdateLLMConfigRequest {
  vendor_name?: string;
  name?: string;
  type?: LLMType;
  status?: LLMStatus;
  api_key?: string | null;
  base_url?: string | null;
  notes?: string | null;
  max_tokens?: number;
  temperature?: number;
  copy_credentials_from_config_id?: string | null;
}

export interface TestLLMConnectionResponse {
  config_id: string;
  status: string;
  message: string;
  latency_ms: number;
}

export interface SampleImageResponse {
  /** A data URL. */
  image: string;
  /** Null: the provider did not say. */
  cost_usd: number | null;
  latency_ms: number;
}
