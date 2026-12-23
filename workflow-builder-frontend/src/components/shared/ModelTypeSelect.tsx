import { useId } from 'react';
import { LLM_TYPE_OPTIONS, type LLMType } from '../../types/llm';
import type { LLMVendorResponse } from '../../types/llmVendors';
import Select from './Select';

/**
 * The types to choose from: what the vendor entry allows, and the saved type of a config until it is changed. A model
 * without an entry may be anything.
 */
export function typesFor(entry: LLMVendorResponse | undefined, savedType?: LLMType): LLMType[] {
  const allowed = entry?.allowed_types ?? LLM_TYPE_OPTIONS.map((o) => o.value);
  return !savedType || allowed.includes(savedType) ? allowed : [savedType, ...allowed];
}

interface ModelTypeSelectProps {
  entry?: LLMVendorResponse;
  /** The type of a config that is edited, while it is still about the same model. */
  savedType?: LLMType;
  value: LLMType;
  onChange: (type: LLMType) => void;
}

export default function ModelTypeSelect({ entry, savedType, value, onChange }: ModelTypeSelectProps) {
  const hintId = useId();
  const types = typesFor(entry, savedType);
  const isFixed = types.length === 1;
  const kind = entry?.modality === 'ocr' ? 'OCR' : entry?.modality;

  let hint = '';
  if (isFixed) hint = `Set by the vendor entry: this is ${/^[aeio]/i.test(kind ?? '') ? 'an' : 'a'} ${kind} model.`;
  else if (!typesFor(entry).includes(value)) {
    hint = 'The vendor entry no longer allows this type. It stays until you choose another one.';
  } else if (entry) hint = 'The types follow the modality in LLM Vendors.';

  return (
    <div className="space-y-1.5">
      <Select
        label="Type"
        value={value}
        disabled={isFixed}
        className="disabled:opacity-100"
        aria-describedby={hint ? hintId : undefined}
        onChange={(e) => onChange(e.target.value as LLMType)}
        options={LLM_TYPE_OPTIONS.filter((o) => types.includes(o.value))}
      />
      {hint && <p id={hintId} className="text-xs text-ink-muted">{hint}</p>}
    </div>
  );
}
