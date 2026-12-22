import { useEffect, useId, useRef, useState } from 'react';
import { TriangleAlert } from 'lucide-react';
import Modal from '../shared/Modal';
import Input from '../shared/Input';
import Select from '../shared/Select';
import Button from '../shared/Button';
import SaveError from '../shared/SaveError';
import { useLLMVendorPrice } from '../../hooks/useLLMVendorPrice';
import type {
  CreateLLMVendorRequest,
  LLMVendorPrice,
  LLMVendorResponse,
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
  vendor_name: string;
  model_name: string;
  input_cost_per_million_tokens: number | '' | null;
  output_cost_per_million_tokens: number | '' | null;
  cached_input_cost_per_million_tokens: number | '' | null;
}

const EMPTY_FORM: VendorForm = {
  vendor_name: '',
  model_name: '',
  input_cost_per_million_tokens: null,
  output_cost_per_million_tokens: null,
  cached_input_cost_per_million_tokens: null,
};

/** An empty field is not a cost of 0: Number('') is. */
const typedCost = (value: string) => (value === '' ? '' : Number(value));

function priceHint(price: LLMVendorPrice | null, differs: boolean): string {
  if (price === null) return 'The price could not be looked up.';
  const {
    input_cost_per_million_tokens: input,
    output_cost_per_million_tokens: output,
    cached_input_cost_per_million_tokens: cached,
  } = price;
  if (input === null && output === null) {
    return `No known price for this model.${price.suggested_model ? ` Did you mean ${price.suggested_model}?` : ''}`;
  }

  const listed = [
    input !== null && `$${input} input`,
    output !== null && `$${output} output`,
    cached != null && `$${cached} cached input`,
  ].filter(Boolean).join(', ');
  const found = differs
    ? `The list price is ${listed} per 1M tokens.`
    : 'List price, in USD. You can change it.';
  if (input !== null && output !== null) return found;
  return `${found} No ${input === null ? 'input' : 'output'} price is known.`;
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
  const price = useLLMVendorPrice(open, vendorName, modelName);
  const listedInput = price?.input_cost_per_million_tokens ?? null;
  const listedOutput = price?.output_cost_per_million_tokens ?? null;
  const listedCached = price?.cached_input_cost_per_million_tokens ?? null;
  const inputCost = form.input_cost_per_million_tokens ?? listedInput ?? '';
  const outputCost = form.output_cost_per_million_tokens ?? listedOutput ?? '';
  const cachedCost = form.cached_input_cost_per_million_tokens ?? listedCached ?? '';
  const differs = (listedInput !== null && listedInput !== inputCost)
    || (listedOutput !== null && listedOutput !== outputCost)
    || (listedCached !== null && listedCached !== cachedCost);
  const suggestedModel = price?.suggested_model;
  const costMissing = inputCost === '' || outputCost === '';
  const asksForCost = hasModel && price !== undefined && costMissing;

  let hint = 'Choose a vendor and a model to look up the price, in USD.';
  if (hasModel && price === undefined) {
    hint = `Looking up the price...${costMissing ? ' You can also enter it yourself.' : ''}`;
  } else if (hasModel && price !== undefined) {
    hint = priceHint(price, differs);
  }
  if (asksForCost) {
    const missing = inputCost !== '' ? 'the output cost' : outputCost !== '' ? 'the input cost' : 'both costs';
    hint += ` ${suggestedModel ? 'If not, enter' : 'Enter'} ${missing} to save, or 0 if it is free.`;
  }

  useEffect(() => {
    if (!open) {
      return;
    }

    if (vendor) {
      setForm({
        vendor_name: vendor.vendor_name,
        model_name: vendor.model_name,
        input_cost_per_million_tokens: vendor.input_cost_per_million_tokens,
        output_cost_per_million_tokens: vendor.output_cost_per_million_tokens,
        cached_input_cost_per_million_tokens: vendor.cached_input_cost_per_million_tokens ?? '',
      });
      return;
    }

    setForm(EMPTY_FORM);
  }, [open, vendor]);

  // A cost that was cleared in a new entry may be filled again once it is about another model.
  const changeModel = (change: Partial<Pick<VendorForm, 'vendor_name' | 'model_name'>>) => {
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
    if (inputCost === '' || outputCost === '') return;
    await onSave({
      vendor_name: vendorName,
      model_name: modelName,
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

  const takeSuggestedModel = (name: string) => {
    changeModel({ model_name: name });
    hintRef.current?.focus();
  };

  return (
    <Modal
      open={open}
      onClose={onClose}
      title={vendor ? 'Edit LLM Vendor' : 'Create LLM Vendor'}
      hasUnsavedInput={
        form.vendor_name !== (vendor?.vendor_name ?? '') || form.model_name !== (vendor?.model_name ?? '')
        || inputCost !== (vendor?.input_cost_per_million_tokens ?? '')
        || outputCost !== (vendor?.output_cost_per_million_tokens ?? '')
        || cachedCost !== (vendor?.cached_input_cost_per_million_tokens ?? '')
      }
    >
      <div className="space-y-4">
        <Select
          label="Vendor"
          tooltip="LiteLLM provider. Requests are sent as <vendor>/<model>."
          value={form.vendor_name}
          aria-describedby={isOpenRouter ? privacyId : undefined}
          onChange={(e) => changeModel({ vendor_name: e.target.value })}
          options={[
            { value: '', label: '-- Select provider --' },
            ...getLiteLLMProviderOptions(vendor?.vendor_name),
          ]}
        />
        {isOpenRouter && (
          <div className="flex items-start gap-2 p-3 rounded-lg bg-amber-500/10 border border-amber-500/20">
            <TriangleAlert size={14} className="mt-0.5 text-amber-400 shrink-0" aria-hidden="true" />
            <p id={privacyId} className="min-w-0 break-words text-xs text-amber-400">
              OpenRouter passes your data on to other providers. Unless you restrict it, that can include
              providers that store it or train on it. This app does not restrict it for you. Choose which
              providers are allowed in your{' '}
              <a
                href="https://openrouter.ai/settings/privacy"
                target="_blank"
                rel="noopener noreferrer"
                className="underline hover:text-amber-300"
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
        <div className="grid grid-cols-2 gap-3">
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
          <Input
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
          <p id={cachedHintId} className="self-end pb-2 text-xs text-spotify-silver">
            Optional. If empty, the normal input price is used.
          </p>
        </div>
        <div className="flex items-center justify-between gap-3">
          <p
            ref={hintRef}
            id={hintId}
            role="status"
            tabIndex={-1}
            className={`min-w-0 break-words text-xs ${asksForCost ? 'text-spotify-yellow' : 'text-spotify-silver'}`}
          >
            {hint}
          </p>
          {differs && (
            <Button type="button" size="sm" variant="secondary" onClick={takeListedPrice} aria-label="Use the list price">
              Use
            </Button>
          )}
          {suggestedModel && (
            <Button
              type="button"
              size="sm"
              variant="secondary"
              className="shrink-0"
              onClick={() => takeSuggestedModel(suggestedModel)}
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
            disabled={!hasModel || costMissing || saving}
          >
            {saving ? 'Saving...' : vendor ? 'Update' : 'Create'}
          </Button>
        </div>
      </div>
    </Modal>
  );
}
