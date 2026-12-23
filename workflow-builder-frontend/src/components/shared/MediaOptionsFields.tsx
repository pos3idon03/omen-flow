import { useId } from 'react';
import type { MediaOptions, ModelInfo, ModelOption } from '../../types/llmVendors';
import {
  invalidOptions, MEDIA_OPTION_LABELS, mediaValues, priceText, valueText, type MediaModality,
} from '../../utils/mediaModels';
import Button from './Button';
import Select from './Select';

interface MediaOptionsTextProps {
  options?: MediaOptions;
  /** Whether the defaults of the model are among the options. */
  isComplete?: boolean;
}

/** The options as text, one per line. */
export function MediaOptionsText({ options = {}, isComplete = false }: MediaOptionsTextProps) {
  const lines = (Object.keys(MEDIA_OPTION_LABELS) as (keyof MediaOptions)[]).filter((name) => options[name] !== undefined);
  if (lines.length === 0) return <p>Options: the defaults of the model</p>;
  return (
    <>
      {lines.map((name) => <p key={name}>{`${MEDIA_OPTION_LABELS[name]}: ${valueText(options[name]!)}`}</p>)}
      {!isComplete && <p>Other options: the defaults of the model</p>}
    </>
  );
}

interface MediaOptionsFieldsProps {
  media: MediaModality;
  /** Undefined while it is loading, null when it could not be loaded. */
  info: ModelInfo | null | undefined;
  chosen: MediaOptions;
  onChange: (chosen: MediaOptions) => void;
  onRetry: () => void;
  /** The price in the vendor entry, for a vendor that publishes none. */
  entryPrice?: number | null;
}

/** What an agent chooses for the images or videos it makes, and what one then costs. */
export default function MediaOptionsFields({ media, info, chosen, onChange, onRetry, entryPrice }: MediaOptionsFieldsProps) {
  const id = useId();
  if (info === undefined) return <p role="status" className="text-sm text-ink-muted">Loading the options...</p>;

  const values = mediaValues(info, chosen);
  const invalid = invalidOptions(info, values);
  const price = priceText(media, info, values, entryPrice);

  const field = (option: ModelOption) => {
    const value = valueText(values[option.name] ?? option.default);
    const isInvalid = invalid.includes(option);
    const errorId = `${id}-${option.name}`;
    const offered = option.values.map((v) => ({ value: valueText(v), label: valueText(v) }));
    return (
      <div key={option.name} className="space-y-1.5">
        <Select
          id={`${errorId}-field`}
          label={MEDIA_OPTION_LABELS[option.name]}
          value={value}
          aria-invalid={isInvalid}
          aria-describedby={isInvalid ? errorId : undefined}
          className={isInvalid ? '!border-danger' : ''}
          onChange={(e) => onChange({ ...values, [option.name]: option.values.find((v) => valueText(v) === e.target.value) })}
          options={isInvalid ? [{ value, label: `${value} (not offered)` }, ...offered] : offered}
        />
        {isInvalid && (
          <p id={errorId} className="text-xs text-danger">{value} is not offered any more. Choose another one.</p>
        )}
      </div>
    );
  };

  const stays = Object.keys(chosen).length > 0 ? ' What was saved stays.' : '';

  return (
    <div className="space-y-3">
      {info?.has_list === false ? (
        <p className="text-sm text-ink-muted">This vendor has no options to choose.</p>
      ) : info?.found ? (
        info.options.length > 0
          ? <div className="grid grid-cols-2 gap-3">{info.options.map(field)}</div>
          : <p className="text-sm text-ink-muted">This model has no options to choose.</p>
      ) : (
        <div className="space-y-2 text-sm text-ink-muted">
          <p role="status">
            {info?.found === false
              ? `The vendor does not list this model, so its options are not known.${stays}`
              : `The options of this model could not be loaded.${stays}`}
          </p>
          <div className="rounded-lg bg-surface-sunken p-3"><MediaOptionsText options={chosen} /></div>
          {info?.found !== false && (
            <Button type="button" size="sm" variant="secondary" onClick={onRetry}>Try again</Button>
          )}
        </div>
      )}
      {invalid.length === 0 && (
        <p role="status" className="text-sm font-medium text-ink">{price ?? 'The price is not known.'}</p>
      )}
    </div>
  );
}
