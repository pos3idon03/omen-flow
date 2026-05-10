export interface WorkflowSummary {
  id: string;
  name: string;
  description: string;
}

export interface LLMConfig {
  id: string;
  name: string;
  provider: string;
  model: string;
}

export interface JobPosition {
  id: string;
  name: string;
  description: string;
  icon: string;
  icon_color: string;
  department_id: string | null;
  department_name: string | null;
  workflows: WorkflowSummary[];
  agents: { id: string; name: string; description: string }[];
}

export interface JobPositionListResponse {
  job_positions: JobPosition[];
  total: number;
}
