export interface WorkflowSummary {
  id: string;
  name: string;
  description: string;
}

export interface AgentSummary {
  id: string;
  name: string;
  description: string;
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
  agents: AgentSummary[];
  created_at?: string;
  updated_at?: string;
}

export interface CreateJobPositionRequest {
  name: string;
  description: string;
  department_id?: string | null;
  icon?: string;
  icon_color?: string;
}

export interface UpdateJobPositionRequest {
  name?: string;
  description?: string;
  department_id?: string | null;
  icon?: string;
  icon_color?: string;
}

export interface JobPositionListResponse {
  job_positions: JobPosition[];
  total: number;
}

export interface AllocateWorkflowsRequest {
  workflow_ids: string[];
}

export interface AllocateAgentsRequest {
  agent_ids: string[];
}

export interface OfficeJobPosition {
  id: string;
  name: string;
  description: string;
  icon: string;
  icon_color: string;
  department_id: string | null;
  department_name: string | null;
  workflow_count: number;
  agent_count: number;
}

export interface OfficeJobPositionsListResponse {
  job_positions: OfficeJobPosition[];
  total: number;
}
