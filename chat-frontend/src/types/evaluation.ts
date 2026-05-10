export interface EvaluationDimension {
  name: string;
  score: number;
  explanation: string;
}

export interface AgentEvaluation {
  threadId: string;
  traceId: string | null;
  overallScore: number | null;
  dimensions: EvaluationDimension[];
  pathTaken: string[];
  status: 'pending' | 'completed' | 'failed';
}

export interface TrajectoryStep {
  node: string;
  status: 'active' | 'completed';
  tools: string[];
}
