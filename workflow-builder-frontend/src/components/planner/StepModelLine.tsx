import type { StepModel } from '../../types/workflowPlanner';
import type { MediaOptions } from '../../types/llmVendors';
import { MEDIA_OPTION_LABELS, valueText } from '../../utils/mediaModels';

/** With what a step makes images or videos, and what one costs. */
export default function StepModelLine({ model: { step, kind, model, options, price }, isNamed }: { model: StepModel; isNamed?: boolean }) {
  const chosen = (Object.keys(options) as (keyof MediaOptions)[])
    .map((name) => `${MEDIA_OPTION_LABELS[name] ?? name}: ${valueText(options[name]!)}`).join(', ');
  const what = `${kind === 'image' ? 'an image' : 'a video'} with ${model}`;
  return (
    <div className="mt-1 break-words text-sm text-ink">
      <p>{isNamed ? `'${step}' makes ${what}` : `Makes ${what}`}</p>
      {chosen && <p className="text-xs text-ink-muted">{chosen}</p>}
      <p className="text-xs text-ink-muted">{price ?? 'Price not known'}</p>
    </div>
  );
}
