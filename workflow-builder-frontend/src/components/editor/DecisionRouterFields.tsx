import Input from '../shared/Input';
import Select from '../shared/Select';
import type { NodeResponse } from '../../types/node';

const FIRST_STEP = '';

interface DecisionRouterFieldsProps {
  config: Record<string, unknown>;
  updateConfig: (key: string, value: unknown) => void;
  /** The steps of the workflow. Only those this router is connected to can be chosen when it runs. */
  workflowNodes?: NodeResponse[];
  nodeName: string;
}

/** A decision model of the settings (such as Jev) chooses which connected step comes next. */
export default function DecisionRouterFields({ config, updateConfig, workflowNodes = [], nodeName }: DecisionRouterFieldsProps) {
  const steps = workflowNodes.filter((n) => !['start', 'end', 'trigger'].includes(n.node_type) && n.name !== nodeName);
  const threshold = config.decision_threshold;

  return (
    <div className="space-y-4">
      <div className="p-3 rounded-lg bg-sky-500/10 border border-sky-500/20">
        <p className="text-[11px] text-sky-300">
          The decision model of the Settings chooses one of the steps this router is connected to, by their names and
          descriptions. Connect it to at least two steps. When the answer is less sure than the threshold, or no decision
          model can answer, it takes the route for unsure answers.
        </p>
      </div>
      <Input
        label="Question"
        placeholder="Which step should handle this message next?"
        value={String(config.decision_instructions ?? '')}
        onChange={(e) => updateConfig('decision_instructions', e.target.value || undefined)}
      />
      <Input
        label="Confidence threshold"
        type="number"
        min={0}
        max={1}
        step={0.05}
        placeholder="From the Settings"
        value={threshold === undefined || threshold === null ? '' : String(threshold)}
        onChange={(e) => updateConfig('decision_threshold', e.target.value === '' ? undefined : Number(e.target.value))}
      />
      <Select
        label="Route for unsure answers"
        value={String(config.low_confidence_route ?? FIRST_STEP)}
        onChange={(e) => updateConfig('low_confidence_route', e.target.value || undefined)}
        options={[
          { value: FIRST_STEP, label: '— The first connected step —' },
          ...steps.map((n) => ({ value: n.id, label: n.name })),
        ]}
      />
    </div>
  );
}
