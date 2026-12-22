export interface LLMVendorResponse {
  id: string;
  vendor_name: string;
  model_name: string;
  input_cost_per_million_tokens: number;
  output_cost_per_million_tokens: number;
  /** Null: not known, so cached input is charged at the normal input price. 0: free. */
  cached_input_cost_per_million_tokens?: number | null;
  created_at?: string | null;
  updated_at?: string | null;
}

/** The list price of a model. Null: no price is known. 0: free. */
export interface LLMVendorPrice {
  input_cost_per_million_tokens: number | null;
  output_cost_per_million_tokens: number | null;
  cached_input_cost_per_million_tokens?: number | null;
  /** A very similar name that the vendor does have. Only when no price is known. */
  suggested_model?: string | null;
}

export interface CreateLLMVendorRequest {
  vendor_name: string;
  model_name: string;
  input_cost_per_million_tokens: number;
  output_cost_per_million_tokens: number;
  cached_input_cost_per_million_tokens: number | null;
}

export interface UpdateLLMVendorRequest {
  vendor_name?: string;
  model_name?: string;
  input_cost_per_million_tokens?: number;
  output_cost_per_million_tokens?: number;
  cached_input_cost_per_million_tokens?: number | null;
}
