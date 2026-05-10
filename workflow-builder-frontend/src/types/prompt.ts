export interface PromptResponse {
  id: string;
  name: string;
  role: string;
  task: string;
  constraints: string;
  structure: string;
  examples: string;
  source?: string;
  created_at?: string;
  updated_at?: string;
}

export interface CreatePromptRequest {
  name: string;
  role?: string;
  task?: string;
  constraints?: string;
  structure?: string;
  examples?: string;
}

export interface UpdatePromptRequest {
  name?: string;
  role?: string;
  task?: string;
  constraints?: string;
  structure?: string;
  examples?: string;
  change_summary?: string;
}

export interface PromptListResponse {
  prompts: PromptResponse[];
  total: number;
}
