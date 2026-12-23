import type { LLMType } from './llm';

export type Modality = 'chat' | 'image' | 'video' | 'embedding' | 'audio' | 'ocr' | 'decision';

export const MODALITY_OPTIONS: { value: Modality; label: string }[] = [
  { value: 'chat', label: 'Chat' },
  { value: 'image', label: 'Image' },
  { value: 'video', label: 'Video' },
  { value: 'embedding', label: 'Embedding' },
  { value: 'audio', label: 'Audio' },
  { value: 'ocr', label: 'OCR' },
  { value: 'decision', label: 'Decision' },
];

export interface LLMVendorResponse {
  id: string;
  vendor_name: string;
  model_name: string;
  modality: Modality;
  /** USD per image or per second of video, for a vendor that publishes no price. Null: not known. */
  price_per_unit?: number | null;
  /** The types an LLM config of this model may have. The first is the default. */
  allowed_types: LLMType[];
  /** Its test asks the vendor's list and makes nothing. So the vendor has a list, with its own prices. */
  free_test?: boolean;
  input_cost_per_million_tokens: number;
  output_cost_per_million_tokens: number;
  /** Null: not known, so cached input is charged at the normal input price. 0: free. */
  cached_input_cost_per_million_tokens?: number | null;
  created_at?: string | null;
  updated_at?: string | null;
}

export type MediaValue = string | number | boolean;

/** What an agent chooses for the images or videos it makes. Left out: the model's default, which is the cheapest. */
export interface MediaOptions {
  resolution?: string;
  aspect_ratio?: string;
  quality?: string;
  output_format?: string;
  duration?: number;
  generate_audio?: boolean;
}

export interface ModelOption {
  name: keyof MediaOptions;
  values: MediaValue[];
  default: MediaValue;
}

export interface ModelPrice {
  usd: number;
  unit: 'image' | 'second';
  /** The options this price is for. Only the ones that change the price. */
  when: Partial<Record<keyof MediaOptions, MediaValue>>;
}

/** What the provider says about a model. */
export interface ModelInfo {
  /** Null: the provider publishes no list, or it could not be read. */
  found: boolean | null;
  /** False: the vendor publishes no list. An older server leaves it out. */
  has_list?: boolean;
  actual_modality: Modality | null;
  allowed_types: LLMType[];
  /** The list prices. Null: no price is known. 0: free. */
  input_cost_per_million_tokens: number | null;
  output_cost_per_million_tokens: number | null;
  cached_input_cost_per_million_tokens?: number | null;
  /** A very similar name that the vendor does have. */
  suggested_model?: string | null;
  options: ModelOption[];
  prices: ModelPrice[];
}

/** The token costs are left out for an image or video model. */
export interface CreateLLMVendorRequest {
  vendor_name: string;
  model_name: string;
  modality: Modality;
  input_cost_per_million_tokens?: number;
  output_cost_per_million_tokens?: number;
  cached_input_cost_per_million_tokens?: number | null;
  price_per_unit?: number | null;
}

export type UpdateLLMVendorRequest = Partial<CreateLLMVendorRequest>;
