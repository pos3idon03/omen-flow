import { useEffect, useId, useRef, useState } from 'react';
import { TriangleAlert } from 'lucide-react';
import Modal from '../shared/Modal';
import Input from '../shared/Input';
import Select from '../shared/Select';
import Button from '../shared/Button';
import SaveError from '../shared/SaveError';
import ProviderOffer from './ProviderOffer';
import { useModelInfo } from '../../hooks/useModelInfo';
import {
  MODALITY_OPTIONS,
  type CreateLLMVendorRequest,
  type LLMVendorResponse,
  type Modality,
  type ModelInfo,
} from '../../types/llmVendors';
import { getLiteLLMProviderOptions } from '../../types/litellmProviders';

interface LLMVendorModalProps {
  open: boolean;
  vendor: LLMVendorResponse | null;
  saving: boolean;
  saveError: string;
  onClose: () => void;
  onSave: (request: CreateLLMVendorRequest) => Promise<void>;
}

/** A cost is null until the person touches it: the list price then stands in for it. '' is one the person cleared. */
interface VendorForm {
  modality: Modality;
  vendor_name: string;
  model_name: string;
  input_cost_per_million_tokens: number | '' | null;
  output_cost_per_million_tokens: number | '' | null;
  cached_input_cost_per_million_tokens: number | '' | null;
  price_per_unit: number | '';
}

const EMPTY_FORM: VendorForm = {
  modality: 'chat',
  vendor_name: '',
  model_name: '',
  input_cost_per_million_tokens: null,
  output_cost_per_million_tokens: null,
  cached_input_cost_per_million_tokens: null,
  price_per_unit: '',
};

/** Its System One API answers decisions. It cannot chat. */
const TYPESAFE = 'typesafe';

/** A provider may list a model for one of these as another one of them, such as an OCR model as a chat model. */
const ANSWERS_IN_TEXT = new Set<Modality>(['chat', 'audio', 'ocr', 'decision']);

const labelOf = (modality: Modality) => MODALITY_OPTIONS.find((o) => o.value === modality)!.label;

/** "a video model", "an OCR model" */
const kindOf = (modality: Modality) => {
  const name = modality === 'ocr' ? 'OCR' : modality;
  return `${/^[aeio]/i.test(name) ? 'an' : 'a'} ${name} model`;
};

/** An empty field is not a cost of 0: Number('') is. */
const typedCost = (value: string) => (value === '' ? '' : Number(value));

const didYouMean = (info: ModelInfo) => (info.suggested_model ? ` Did you mean ${info.suggested_model}?` : '');

function priceHint(info: ModelInfo | null, differs: boolean, inputOnly: boolean): string {
  if (info === null) return 'The price could not be looked up.';
  const input = info.input_cost_per_million_tokens;
  const output = inputOnly ? null : info.output_cost_per_million_tokens;
  const cached = inputOnly ? null : info.cached_input_cost_per_million_tokens;
  if (input === null && output === null) return `No known price for this model.${didYouMean(info)}`;

  const listed = [
    input !== null && `$${input} input`,
    output !== null && `$${output} output`,
    cached != null && `$${cached} cached input`,
  ].filter(Boolean).join(', ');
  const found = differs
    ? `The list price is ${listed} per 1M tokens.`
    : 'List price, in USD. You can change it.';
  if (input !== null && (output !== null || inputOnly)) return found;
  return `${found} No ${input === null ? 'input' : 'output'} price is known.`;
}

/** The same for a model that is paid per image or per second. */
function offerHint(info: ModelInfo | null, isOpenRouter: boolean, hasTypedPrice: boolean): string {
  if (info === null) return 'The model could not be looked up. You can still save it.';
  if (info.found === false) return `The vendor does not list this model.${didYouMean(info)}`;
  if (info.has_list === false) {
    return hasTypedPrice ? 'The vendor publishes no price.' : 'The vendor publishes no price. Without a price, its cost is recorded as $0.';
  }
  const charge = isOpenRouter ? 'What OpenRouter charges is what gets recorded.' : '';
  return info.prices.length > 0 ? charge : `No price is known for this model. ${charge}`.trim();
}

export default function LLMVendorModal({
  open,
  vendor,
  saving,
  saveError,
  onClose,
  onSave,
}: LLMVendorModalProps) {
  const [form, setForm] = useState<VendorForm>(EMPTY_FORM);
  const hintId = useId();
  const privacyId = useId();
  const cachedHintId = useId();
  const hintRef = useRef<HTMLParagraphElement>(null);

  const vendorName = form.vendor_name.trim();
  const modelName = form.model_name.trim();
  const isOpenRouter = vendorName === 'openrouter';
  const hasModel = !!vendorName && !!modelName;
  const { modality } = form;
  const media = modality === 'image' || modality === 'video' ? modality : null;
  const inputOnly = modality === 'embedding';
  const { info } = useModelInfo(open, vendorName, modality, modelName);
  const listedInput = info?.input_cost_per_million_tokens ?? null;
  const listedOutput = inputOnly ? null : info?.output_cost_per_million_tokens ?? null;
  const listedCached = inputOnly ? null : info?.cached_input_cost_per_million_tokens ?? null;
  const inputCost = form.input_cost_per_million_tokens ?? listedInput ?? '';
  const outputCost = inputOnly ? 0 : form.output_cost_per_million_tokens ?? listedOutput ?? '';
  const cachedCost = inputOnly ? '' : form.cached_input_cost_per_million_tokens ?? listedCached ?? '';
  const differs = !media && ((listedInput !== null && listedInput !== inputCost)
    || (listedOutput !== null && listedOutput !== outputCost)
    || (listedCached !== null && listedCached !== cachedCost));
  const suggestedModel = info?.suggested_model;
  const costMissing = !media && (inputCost === '' || outputCost === '');
  const asksForCost = hasModel && info !== undefined && costMissing;
  const actual = info?.actual_modality;
  const otherModality = actual && actual !== modality ? actual : null;
  const wrongModality = !!otherModality && !(ANSWERS_IN_TEXT.has(otherModality) && ANSWERS_IN_TEXT.has(modality));
  const asksForPrice = !!media && hasModel && info !== undefined && !info?.prices.length && !wrongModality;
  const unit = media === 'video' ? 'second' : 'image';

  let hint = `Choose a vendor and a model to look up the ${media ? 'model' : 'price, in USD'}.`;
  if (hasModel && info === undefined) {
    hint = media
      ? 'Looking up the model...'
      : `Looking up the price...${costMissing ? ' You can also enter it yourself.' : ''}`;
  } else if (hasModel && info !== undefined) {
    hint = media ? offerHint(info, isOpenRouter, form.price_per_unit !== '') : priceHint(info, differs, inputOnly);
  }
  if (asksForCost) {
    const missing = inputCost !== '' ? 'the output cost'
      : outputCost !== '' ? 'the input cost' : 'both costs';
    hint += ` ${suggestedModel ? 'If not, enter' : 'Enter'} ${missing} to save, or 0 if it is free.`;
  }
  if (otherModality) {
    const what = `This is ${kindOf(otherModality)}.`;
    hint = wrongModality ? `${what} It cannot be saved as ${kindOf(modality)}.` : `${what} ${hint}`;
  }

  useEffect(() => {
    if (!open) {
      return;
    }

    if (vendor) {
      setForm({
        modality: vendor.modality,
        vendor_name: vendor.vendor_name,
        model_name: vendor.model_name,
        input_cost_per_million_tokens: vendor.input_cost_per_million_tokens,
        output_cost_per_million_tokens: vendor.output_cost_per_million_tokens,
        cached_input_cost_per_million_tokens: vendor.cached_input_cost_per_million_tokens ?? '',
        price_per_unit: vendor.price_per_unit ?? '',
      });
      return;
    }

    setForm(EMPTY_FORM);
  }, [open, vendor]);

  // A cost that was cleared in a new entry may be filled again once it is about another model.
  const changeModel = (change: Partial<Pick<VendorForm, 'vendor_name' | 'model_name' | 'modality'>>) => {
    const refillable = (cost: number | '' | null) => (cost === '' && !vendor ? null : cost);
    setForm((current) => ({
      ...current,
      ...change,
      input_cost_per_million_tokens: refillable(current.input_cost_per_million_tokens),
      output_cost_per_million_tokens: refillable(current.output_cost_per_million_tokens),
      cached_input_cost_per_million_tokens: refillable(current.cached_input_cost_per_million_tokens),
    }));
  };

  const handleSubmit = async () => {
    const model = { vendor_name: vendorName, model_name: modelName, modality };
    if (media) {
      const typedPrice = form.price_per_unit === '' ? null : form.price_per_unit;
      await onSave({ ...model, price_per_unit: info?.prices.length ? null : typedPrice });
      return;
    }
    if (inputCost === '' || outputCost === '') return;
    await onSave({
      ...model,
      input_cost_per_million_tokens: inputCost,
      output_cost_per_million_tokens: outputCost,
      cached_input_cost_per_million_tokens: cachedCost === '' ? null : cachedCost,
    });
  };

  // A saved entry takes the price as its own. In a new one the costs follow the model again.
  const takeListedPrice = () => {
    setForm((current) => ({
      ...current,
      ...(listedInput !== null && { input_cost_per_million_tokens: vendor ? listedInput : null }),
      ...(listedOutput !== null && { output_cost_per_million_tokens: vendor ? listedOutput : null }),
      ...(listedCached !== null && { cached_input_cost_per_million_tokens: vendor ? listedCached : null }),
    }));
    // The button goes away, and would take the focus with it.
    hintRef.current?.focus();
  };

  const takeSuggestion = (change: Parameters<typeof changeModel>[0]) => {
    changeModel(change);
    hintRef.current?.focus();
  };

  return (
    <Modal
      open={open}
      onClose={onClose}
      title={vendor ? 'Edit LLM Vendor' : 'Create LLM Vendor'}
      hasUnsavedInput={
        modality !== (vendor?.modality ?? 'chat') || form.price_per_unit !== (vendor?.price_per_unit ?? '')
        || form.vendor_name !== (vendor?.vendor_name ?? '') || form.model_name !== (vendor?.model_name ?? '')
        || (!media && (inputCost !== (vendor?.input_cost_per_million_tokens ?? '')
        || outputCost !== (vendor?.output_cost_per_million_tokens ?? '')
        || cachedCost !== (vendor?.cached_input_cost_per_million_tokens ?? '')))
      }
    >
      <div className="space-y-4">
        <Select
          label="Modality"
          tooltip="What the model makes. It decides how the model is paid and what it can be used for."
          value={modality}
          onChange={(e) => changeModel({ modality: e.target.value as Modality })}
          options={MODALITY_OPTIONS}
        />
        <Select
          label="Vendor"
          tooltip="LiteLLM provider. Requests are sent as <vendor>/<model>."
          value={form.vendor_name}
          aria-describedby={isOpenRouter ? privacyId : undefined}
          onChange={(e) => changeModel({
            vendor_name: e.target.value,
            ...(e.target.value === TYPESAFE && { modality: 'decision' }),
          })}
          options={[
            { value: '', label: '-- Select provider --' },
            ...getLiteLLMProviderOptions(vendor?.vendor_name),
          ]}
        />
        {isOpenRouter && (
          <div className="flex items-start gap-2 p-3 rounded-lg bg-warning-soft border border-warning/40">
            <TriangleAlert size={14} className="mt-0.5 text-warning shrink-0" aria-hidden="true" />
            <p id={privacyId} className="min-w-0 break-words text-xs text-warning">
              OpenRouter passes your data on to other providers. Unless you restrict it, that can include
              providers that store it or train on it. This app does not restrict it for you. Choose which
              providers are allowed in your{' '}
              <a
                href="https://openrouter.ai/settings/privacy"
                target="_blank"
                rel="noopener noreferrer"
                className="underline hover:text-warning"
              >
                OpenRouter privacy settings
              </a>.
            </p>
          </div>
        )}
        <Input
          label="Model"
          placeholder={isOpenRouter ? 'openai/gpt-4o' : 'gpt-4o'}
          value={form.model_name}
          onChange={(e) => changeModel({ model_name: e.target.value.toLowerCase() })}
        />
        {media && info && !wrongModality && <ProviderOffer info={info} />}
        {asksForPrice && (
          <Input
            label={`Price per ${unit} (optional)`}
            tooltip={`In USD. Used to show what ${media === 'video' ? 'a video' : 'an image'} costs, because the vendor gives no price.`}
            type="number"
            min="0"
            step="0.000001"
            value={form.price_per_unit}
            onChange={(e) => setForm((current) => ({ ...current, price_per_unit: typedCost(e.target.value) }))}
          />
        )}
        {!media && !wrongModality && <div className="grid grid-cols-2 gap-3">
          <Input
            label="Input Cost / 1M Tokens"
            type="number"
            min="0"
            step="0.000001"
            aria-describedby={hintId}
            value={inputCost}
            onChange={(e) => setForm((current) => ({
              ...current,
              input_cost_per_million_tokens: typedCost(e.target.value),
            }))}
          />
          {!inputOnly && <><Input
            label="Output Cost / 1M Tokens"
            type="number"
            min="0"
            step="0.000001"
            aria-describedby={hintId}
            value={outputCost}
            onChange={(e) => setForm((current) => ({
              ...current,
              output_cost_per_million_tokens: typedCost(e.target.value),
            }))}
          />
          <Input
            label="Cached Input Cost / 1M Tokens"
            type="number"
            min="0"
            step="0.000001"
            aria-describedby={`${cachedHintId} ${hintId}`}
            value={cachedCost}
            onChange={(e) => setForm((current) => ({
              ...current,
              cached_input_cost_per_million_tokens: typedCost(e.target.value),
            }))}
          />
          <p id={cachedHintId} className="self-end pb-2 text-xs text-ink-muted">
            Optional. If empty, the normal input price is used.
          </p></>}
        </div>}
        <div className="flex items-center justify-between gap-3">
          <p
            ref={hintRef}
            id={hintId}
            role="status"
            tabIndex={-1}
            className={`min-w-0 break-words text-xs ${asksForCost || wrongModality ? 'text-warning' : 'text-ink-muted'}`}
          >
            {hint}
          </p>
          {differs && !wrongModality && (
            <Button type="button" size="sm" variant="secondary" onClick={takeListedPrice} aria-label="Use the list price">
              Use
            </Button>
          )}
          {otherModality && (
            <Button
              type="button"
              size="sm"
              variant="secondary"
              className="shrink-0"
              onClick={() => takeSuggestion({ modality: otherModality })}
            >
              Switch to {labelOf(otherModality)}
            </Button>
          )}
          {suggestedModel && (
            <Button
              type="button"
              size="sm"
              variant="secondary"
              className="shrink-0"
              onClick={() => takeSuggestion({ model_name: suggestedModel })}
              aria-label={`Use name ${suggestedModel}`}
            >
              Use name
            </Button>
          )}
        </div>
        <SaveError text={saveError} />
        <div className="flex justify-end gap-3 pt-2">
          <Button variant="secondary" onClick={onClose}>Cancel</Button>
          <Button
            onClick={handleSubmit}
            disabled={!hasModel || costMissing || wrongModality || (!!media && info === undefined) || saving}
          >
            {saving ? 'Saving...' : vendor ? 'Update' : 'Create'}
          </Button>
        </div>
      </div>
    </Modal>
  );
}
