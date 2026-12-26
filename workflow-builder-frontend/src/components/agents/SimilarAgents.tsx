import { Link } from 'react-router-dom';
import type { SimilarAgent } from '../../types/agent';
import Button from '../shared/Button';

interface SimilarAgentsProps {
  agents: SimilarAgent[];
  /** Without it an agent can only be looked at. */
  onUse?: (agent: SimilarAgent) => void;
}

/** Agents that may already do the work. They open in a new tab, so that nothing that was typed is lost. */
export default function SimilarAgents({ agents, onUse }: SimilarAgentsProps) {
  if (agents.length === 0) return null;
  return (
    <section role="status" className="rounded-lg border border-line bg-surface-sunken p-3">
      <h3 className="text-sm font-semibold text-ink">{agents.length === 1 ? 'This agent' : 'These agents'} may already do this</h3>
      <ul>
        {agents.map((agent) => (
          <li key={agent.id} className="flex items-start justify-between gap-3 border-b border-line py-2 last:border-0 last:pb-0">
            <div className="min-w-0 break-words">
              <Link to={`/agents/${agent.id}`} target="_blank" className="text-sm font-medium text-accent-ink hover:underline">{agent.name}</Link>
              <p className="line-clamp-3 text-xs text-ink-muted">{agent.reason || agent.description || 'No description'}</p>
            </div>
            {onUse && <Button type="button" size="sm" variant="secondary" className="shrink-0" onClick={() => onUse(agent)}>Use this agent</Button>}
          </li>
        ))}
      </ul>
    </section>
  );
}
