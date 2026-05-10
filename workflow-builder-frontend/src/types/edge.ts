export interface EdgeResponse {
  id: string;
  workflow_id: string;
  source_id: string;
  target_id: string;
  condition: string | null;
  source_handle?: string | null;
  target_handle?: string | null;
}

export interface CreateEdgeRequest {
  source_id: string;
  target_id: string;
  condition?: string;
  source_handle?: string;
  target_handle?: string;
}

export interface CreateEdgeResponse {
  primary_edge: EdgeResponse;
  auto_created_nodes: Record<string, unknown>[];
  auto_created_edges: EdgeResponse[];
}

export interface EdgeListResponse {
  edges: EdgeResponse[];
  total: number;
}
