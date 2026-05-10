export interface WorkflowMemory {
  id: string;
  workflow_id: string | null;
  tool_id: string | null;
  memory_type: 'lesson' | 'tool_pattern' | 'plan_outcome' | 'domain_insight';
  scope: 'workflow' | 'org' | 'tool';
  content: string;
  source_thread_id: string;
  access_count: number;
  pinned: boolean;
  source: 'auto' | 'human';
  created_at: string;
}

export interface UpdateMemoryRequest {
  content?: string;
  memory_type?: WorkflowMemory['memory_type'];
  pinned?: boolean;
}

export interface CreateMemoryRequest {
  content: string;
  memory_type: WorkflowMemory['memory_type'];
  scope?: 'workflow' | 'org' | 'tool';
  pinned?: boolean;
  tool_id?: string;
}
