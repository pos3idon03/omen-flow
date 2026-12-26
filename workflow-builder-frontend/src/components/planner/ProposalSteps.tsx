import { useEffect, useRef, type ReactNode } from 'react';
import { Link } from 'react-router-dom';
import {
  NODE_TYPE_COLORS, NODE_TYPE_LABELS, type AgentConfig, type HumanConfig, type RouterConfig, type TransformerConfig,
} from '../../types/node';
import type { Step, StepModel } from '../../types/workflowPlanner';
import { fromMinutes } from '../../utils/approvalExpiry';
import { instructionsOf, linkOf } from '../../utils/agentLink';
import { conditionText, rulesOf } from '../../utils/flowHelpers';
import { waysOf, type Drawn } from '../../utils/proposal';
import { VisibleText } from '../shared/ActionArguments';
import StepModelLine from './StepModelLine';

interface ProposalStepsProps {
  steps: Step[];
  models: StepModel[];
  drawn: Drawn;
  selected: string | null;
  onSelect: (id: string | null) => void;
}

/** In a bundle a tool goes by its name, not by an id. */
type BundledAgent = Omit<AgentConfig, 'skills'> & { skills?: { tool?: { name?: string; source_tool?: string | null } }[] };

function Entry({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="mt-2">
      <dt className="text-xs font-medium text-ink-subtle">{label}</dt>
      <dd className="mt-0.5 whitespace-pre-wrap break-words text-sm text-ink">{children}</dd>
    </div>
  );
}

function Code({ label, children }: { label: string; children?: string }) {
  return (
    <Entry label={label}>
      <pre tabIndex={0} aria-label={label} className="max-h-80 overflow-auto rounded-md bg-surface-sunken p-3 text-xs">
        <code>{children}</code>
      </pre>
    </Entry>
  );
}

/** The tools with which an agent asks before each action. They go by their source when they are built in. */
function askedTools({ skills = [], skill_approval_configs: approvals = {} }: BundledAgent): string[] {
  return Object.keys(approvals)
    .filter((key) => approvals[key].enabled)
    .map((key) => skills.find(({ tool }) => tool?.source_tool === key)?.tool?.name ?? key);
}

/** All that a person approves with this step, beside its name and its reason. */
function detailsOf(step: Step, drawn: Drawn): [title: string, entries: ReactNode] {
  if (step.node_type === 'transformer') {
    const { description_of_step, code, sample_input } = step.config as TransformerConfig;
    return ['Show the code and its sample', (
      <>
        <Entry label="What it does">{description_of_step}</Entry>
        <Code label="Code">{code}</Code>
        <Code label="Sample input">{sample_input}</Code>
      </>
    )];
  }
  if (step.node_type === 'router') {
    const config = step.config as RouterConfig;
    const nameOf = (id?: string) => drawn.nodes.find((node) => node.id === id)?.data.label as string;
    if (config.router_type !== 'decision') {
      return ['Show the rules', (
        <Entry label="The first rule that fits decides">
          {rulesOf(config).map((rule, index) => (
            <span key={index} className="block">{conditionText(rule)}: {nameOf(rule.target)}</span>
          ))}
          <span className="block">Otherwise: {nameOf(config.otherwise_route)}</span>
        </Entry>
      )];
    }
    return ['Show the question', (
      <>
        <Entry label="Question for the model">{config.decision_instructions}</Entry>
        <Entry label="It chooses one of">{waysOf(step, drawn).map(({ to }) => to).join(', ')}</Entry>
        <Entry label="When it is not sure">{nameOf(config.low_confidence_route)}</Entry>
      </>
    )];
  }
  if (step.node_type === 'human') {
    const { text, unit } = fromMinutes((step.config as HumanConfig).expires_after_minutes);
    return ['Show what the reviewer is asked', (
      <>
        <Entry label="Question for the reviewer">{step.description}</Entry>
        <Entry label="Time to answer">
          {text ? `${text} ${text === '1' ? unit.slice(0, -1) : unit}. After that it counts as rejected.` : 'No limit'}
        </Entry>
      </>
    )];
  }
  const link = linkOf(step.config);
  if (link) {
    return ['Show the shared agent', (
      <>
        <Entry label="Shared agent">
          <Link to={`/agents/${link.agent_id}`} target="_blank" className="text-accent-ink hover:underline">{step.sharedAgent}</Link>
        </Entry>
        <Entry label="Instructions only for this step">{instructionsOf(step.config) || 'None'}</Entry>
        <Entry label="Everything else">Its role, task, model and tools are those of the agent.</Entry>
      </>
    )];
  }
  const agent = step.config as BundledAgent;
  const { role, task, constraints, structure } = agent.prompt ?? {};
  return ['Show the instructions and tools', (
    <>
      <Entry label="Role">{role}</Entry>
      <Entry label="Task">{task}</Entry>
      <Entry label="Limits">{constraints || 'None'}</Entry>
      <Entry label="Structure of the answer">{structure || 'Free'}</Entry>
      <Entry label="Form of the answer">{agent.output_format === 'json' ? 'Data for the next step (JSON)' : 'Text'}</Entry>
      <Entry label="Tools">{(agent.skills ?? []).map(({ tool }) => tool?.name).join(', ') || 'None'}</Entry>
      <Entry label="Documents">{step.needsKnowledge ? 'Needs a knowledge store, which you choose afterwards' : 'None needed'}</Entry>
    </>
  )];
}

/** The steps in words. Choosing one marks it in the diagram, and the other way round. */
export default function ProposalSteps({ steps, models, drawn, selected, onSelect }: ProposalStepsProps) {
  const chosen = useRef<HTMLLIElement>(null);
  useEffect(() => {
    chosen.current?.scrollIntoView?.({ block: 'nearest' }); // gives a promise in newer browsers
  }, [selected]);

  return (
    <ol aria-label="Steps" className="divide-y divide-line">
      {steps.map((step, index) => {
        const isChosen = step.id === selected;
        const asked = step.node_type === 'agent' ? askedTools(step.config as BundledAgent) : [];
        const [title, entries] = detailsOf(step, drawn);
        return (
          <li key={step.id} ref={isChosen ? chosen : undefined} className={`px-4 py-3 ${isChosen ? 'bg-accent-soft' : ''}`}>
            <button
              type="button"
              aria-pressed={isChosen}
              onClick={() => onSelect(isChosen ? null : step.id)}
              className="group flex w-full items-baseline gap-2 rounded-sm text-left"
            >
              <span className="text-xs tabular-nums text-ink-subtle">{index + 1}.</span>
              <span className="min-w-0 flex-1 break-words text-sm font-semibold text-ink group-hover:text-accent-ink">{step.name}</span>
              <span className="flex shrink-0 items-center gap-1.5 text-xs text-ink-muted">
                <span aria-hidden className="h-2 w-2 rounded-full" style={{ backgroundColor: NODE_TYPE_COLORS[step.node_type] }} />
                {NODE_TYPE_LABELS[step.node_type]}
              </span>
            </button>
            <p className="mt-1 break-words text-sm text-ink-muted">{step.why}</p>
            {models.filter((model) => model.step === step.name).map((model) => <StepModelLine key={model.model} model={model} />)}
            {step.sharedAgent && (
              <p className="mt-1 break-words text-sm text-ink">Uses the shared agent <VisibleText text={step.sharedAgent} /></p>
            )}
            {step.templates.length > 0 && (
              <p className="mt-1 break-words text-sm text-ink">Templates / Artifacts: <VisibleText text={step.templates.join(', ')} /></p>
            )}
            {asked.length > 0 && (
              <p className="mt-1 break-words text-sm text-ink">Asks for an approval before each action with {asked.join(' and ')}.</p>
            )}
            <p className="mt-1 break-words text-xs text-ink-subtle">
              Next: {waysOf(step, drawn).map(({ when, to }) => (when ? `${when}: ${to}` : to)).join('; ')}
            </p>
            <details className="mt-2">
              <summary className="cursor-pointer rounded-sm text-xs font-medium text-accent-ink hover:underline">{title}</summary>
              <dl>{entries}</dl>
            </details>
          </li>
        );
      })}
    </ol>
  );
}
