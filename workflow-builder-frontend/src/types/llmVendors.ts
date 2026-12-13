export interface LLMVendorResponse {
  id: string;
  vendor_name: string;
  model_name: string;
  input_cost_per_million_tokens: number;
  output_cost_per_million_tokens: number;
  created_at?: string | null;
  updated_at?: string | null;
}

/** LiteLLM's list price. Null: no price is known. 0: free. */
export interface LLMVendorPrice {
  input_cost_per_million_tokens: number | null;
  output_cost_per_million_tokens: number | null;
}

export interface CreateLLMVendorRequest {
  vendor_name: string;
  model_name: string;
  input_cost_per_million_tokens: number;
  output_cost_per_million_tokens: number;
}

export interface UpdateLLMVendorRequest {
  vendor_name?: string;
  model_name?: string;
  input_cost_per_million_tokens?: number;
  output_cost_per_million_tokens?: number;
}
