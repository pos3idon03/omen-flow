export interface Department {
  id: string;
  name: string;
  description: string;
  color: string;
  icon: string;
  created_at?: string;
  updated_at?: string;
}

export interface CreateDepartmentRequest {
  name: string;
  description: string;
  color: string;
  icon: string;
}

export interface UpdateDepartmentRequest {
  name?: string;
  description?: string;
  color?: string;
  icon?: string;
}

export interface DepartmentListResponse {
  departments: Department[];
  total: number;
}

export interface OfficeAgent {
  node_id: string;
  node_name: string;
  node_type: string;
  workflow_id: string;
  workflow_name: string;
  department_id: string;
  description: string;
}

export interface OfficeAgentsListResponse {
  agents: OfficeAgent[];
  total: number;
}

export interface AgentStatusEvent {
  node_id: string;
  node_name: string;
  workflow_id: string;
  department_id: string;
  status: 'thinking' | 'doing' | 'idle';
  detail: string;
}
