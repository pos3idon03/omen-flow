import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { useCanBuild } from '../../hooks/useRole';
import { listVersions } from '../../api/versions';
import { useAgentStore } from '../../stores/agentStore';
import type { VersionSummary } from '../../types/version';
import { asCopy, instructionsOf, isWhole, linkedTo, linkOf } from '../../utils/agentLink';
import { askFirst } from '../shared/askFirst';
import Button from '../shared/Button';
import ModelSummary from '../shared/ModelSummary';
import Select from '../shared/Select';
import TextArea from '../shared/TextArea';
import type { InlineLLMConfig } from '../../types/node';
import VersionDiffModal from '../versioning/VersionDiffModal';

const NOW = 'current';

interface LinkedAgentFieldsProps {
  config: Record<string, unknown>;
  onConfigChange: (config: Record<string, unknown>) => void;
}

/** Whether a step has settings of its own or those of a shared agent, and of which version. */
export default function LinkedAgentFields({ config, onConfigChange }: LinkedAgentFieldsProps) {
  const canBuild = useCanBuild();
  const { agents, loading, error, fetchAgents } = useAgentStore();
  const [found, setFound] = useState<{ of: string; versions: VersionSummary[] } | null>(null);
  const [comparing, setComparing] = useState(false);

  const link = linkOf(config);
  const agentId = link?.agent_id;
  const agent = agents.find((a) => a.id === agentId);

  useEffect(() => { fetchAgents(); }, [fetchAgents]);
  useEffect(() => {
    if (!agentId) return;
    let left = false;
    listVersions('agent', agentId).then(({ versions }) => { if (!left) setFound({ of: agentId, versions }); }, () => {});
    return () => { left = true; };
  }, [agentId]);

  const versions = found && found.of === agentId ? found.versions : [];
  const fixed = link?.version;
  const kept = versions.find((v) => v.sha === fixed);
  const isBehind = !!kept && versions[0] !== kept;

  const choose = async (id: string) => {
    if (id === (agentId ?? '')) return;
    if (!id) {
      onConfigChange(asCopy(config));
      return;
    }
    if (!link && isWhole(config) && !await askFirst({
      title: 'Use the shared agent in this step?',
      text: 'It replaces the model, prompt, tools and all other settings that this step has now.',
      action: 'Replace',
      danger: true,
    })) return;
    onConfigChange(linkedTo(config, id, null));
  };

  const mayCopy = isWhole(config);
  const gone = link && !agent && !loading && !error;

  return (
    <div className="space-y-4">
      <Select
        label="Shared agent"
        disabled={!canBuild}
        value={agentId ?? ''}
        onChange={(e) => void choose(e.target.value)}
        options={[
          ...(!link || mayCopy ? [{ value: '', label: 'None: this step has settings of its own' }] : []),
          ...(link && !agent ? [{ value: link.agent_id, label: gone ? 'An agent that was deleted' : 'Loading...' }] : []),
          ...agents.map((a) => ({ value: a.id, label: a.name })),
        ]}
      />
      {error && <p role="alert" className="text-sm text-danger">{error}</p>}
      {gone && (
        <p role="alert" className="text-sm text-danger">
          {fixed
            ? 'This agent was deleted. The step goes on with the version that it has.'
            : 'This agent was deleted, so the workflow cannot run. Choose another agent.'}
        </p>
      )}

      {link && (
        <>
          <Select
            label="Version"
            disabled={!canBuild || !agent}
            value={fixed ?? ''}
            onChange={(e) => onConfigChange(linkedTo(config, link.agent_id, e.target.value || null))}
            options={[
              { value: '', label: 'Always the newest' },
              { value: NOW, label: 'Keep it as it is now' },
              ...(fixed && fixed !== NOW && !kept ? [{ value: fixed, label: `Version ${fixed.slice(0, 8)}` }] : []),
              ...versions.map((v) => ({
                value: v.sha,
                label: `Version ${v.short_sha}, ${new Date(v.timestamp).toLocaleString()}${v.author ? `, ${v.author}` : ''}`,
              })),
            ]}
          />
          <div role="status" className={`rounded-lg p-3 text-sm ${isBehind ? 'bg-warning-soft text-warning' : 'bg-surface-sunken text-ink-muted'}`}>
            {!fixed && (agent?.needs_approval
              ? 'Every change of the agent reaches this step once another person has approved it.'
              : 'Every saved change of the agent reaches this step at once.')}
            {fixed && !isBehind && 'This step stays on this version when the agent changes.'}
            {isBehind && 'The agent has a newer version. This step stays on its own until you choose another.'}
            {isBehind && (
              <div className="mt-2 flex flex-wrap gap-2">
                <Button size="sm" variant="secondary" onClick={() => setComparing(true)}>Compare</Button>
                {canBuild && (
                  <Button size="sm" onClick={() => onConfigChange(linkedTo(config, link.agent_id, versions[0].sha))}>Take the newest</Button>
                )}
              </div>
            )}
          </div>

          {agent && !fixed && (
            <div className="rounded-lg border border-line p-3 text-sm text-ink-muted">
              {agent.description && <p className="mb-2">{agent.description}</p>}
              <ModelSummary config={agent.config.llm_config as InlineLLMConfig | undefined} />
            </div>
          )}
          {agent && (
            <Link to={`/agents/${agent.id}`} className="inline-block text-sm text-accent-ink hover:underline">Open the agent</Link>
          )}

          <TextArea
            label="Instructions only for this step"
            placeholder="e.g. Answer in at most three sentences."
            rows={5}
            readOnly={!canBuild}
            value={instructionsOf(config)}
            onChange={(e) => onConfigChange({ ...config, step_instructions: e.target.value })}
          />
          <p className="text-xs text-ink-subtle">
            They come after the task of the agent. Everything else, such as its model and tools, is changed in the agent.
            {!mayCopy && ' Once this step is saved, you can also make it a copy with settings of its own.'}
          </p>
        </>
      )}

      {link && kept && (
        <VersionDiffModal
          open={comparing}
          onClose={() => setComparing(false)}
          entityType="agent"
          entityId={link.agent_id}
          version={kept}
          readOnly
        />
      )}
    </div>
  );
}
