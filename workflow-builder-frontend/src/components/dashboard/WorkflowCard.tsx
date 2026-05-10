import { useNavigate } from 'react-router-dom';
import { GitFork, Clock, Trash2, ExternalLink } from 'lucide-react';
import type { WorkflowSummary } from '../../types/workflow';

interface WorkflowCardProps {
  workflow: WorkflowSummary;
  onDelete: (id: string) => void;
}

export default function WorkflowCard({ workflow, onDelete }: WorkflowCardProps) {
  const navigate = useNavigate();
  const created = new Date(workflow.created_at).toLocaleDateString();

  return (
    <div
      className="spotify-card cursor-pointer group relative"
      onClick={() => navigate(`/workflows/${workflow.id}`)}
    >
      <div className="flex items-start justify-between mb-3">
        <div className="flex-1 min-w-0">
          <h3 className="text-base font-bold text-spotify-white truncate group-hover:text-spotify-green transition-colors">
            {workflow.name}
          </h3>
          <p className="text-xs text-spotify-silver mt-1 line-clamp-2">
            {workflow.description || 'No description'}
          </p>
        </div>
        <ExternalLink
          size={16}
          className="text-spotify-lightgray group-hover:text-spotify-green transition-colors shrink-0 ml-2"
        />
      </div>

      <div className="flex items-center gap-4 text-xs text-spotify-lightgray">
        <span className="flex items-center gap-1">
          <GitFork size={12} />
          {workflow.node_count} nodes, {workflow.edge_count} edges
        </span>
        <span className="flex items-center gap-1">
          <Clock size={12} />
          {created}
        </span>
      </div>

      <button
        onClick={(e) => {
          e.stopPropagation();
          onDelete(workflow.id);
        }}
        className="absolute top-3 right-3 opacity-0 group-hover:opacity-100 text-spotify-lightgray
          hover:text-spotify-red transition-all p-1 rounded"
      >
        <Trash2 size={14} />
      </button>
    </div>
  );
}
