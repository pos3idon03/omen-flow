export interface LLMVendorResponse {
  id: string;
  vendor_name: string;
  model_name: string;
  input_cost_per_million_tokens: number;
  output_cost_per_million_tokens: number;
  created_at?: string | null;
  updated_at?: string | null;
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
