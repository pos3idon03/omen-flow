import Input from '../shared/Input';
import StepSelect, { type NextSteps } from './StepSelect';

interface DecisionRouterFieldsProps extends NextSteps {
  config: Record<string, unknown>;
  updateConfig: (key: string, value: unknown) => void;
}

/** A decision model of the settings (such as Jev) chooses which connected step comes next. */
export default function DecisionRouterFields({ config, updateConfig, ...next }: DecisionRouterFieldsProps) {
  const threshold = config.decision_threshold;

  return (
    <div className="space-y-4">
      <p className="text-xs text-spotify-silver">
        The decision model of the Settings chooses one of the connected steps, by their names and descriptions. Connect
        at least two. When it is less sure than the threshold, or cannot answer, the step for unsure answers comes next.
      </p>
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
      <StepSelect
        {...next}
        label="Step for unsure answers"
        empty="— The first connected step —"
        value={config.low_confidence_route as string | undefined}
        onChange={(id) => updateConfig('low_confidence_route', id)}
      />
    </div>
  );
}
