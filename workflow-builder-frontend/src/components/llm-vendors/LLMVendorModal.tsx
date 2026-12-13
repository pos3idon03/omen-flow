import { useEffect, useState } from 'react';
import Modal from '../shared/Modal';
import Input from '../shared/Input';
import Select from '../shared/Select';
import Button from '../shared/Button';
import SaveError from '../shared/SaveError';
import type {
  CreateLLMVendorRequest,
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

const EMPTY_FORM: CreateLLMVendorRequest = {
  vendor_name: '',
  model_name: '',
  input_cost_per_million_tokens: 0,
  output_cost_per_million_tokens: 0,
};

export default function LLMVendorModal({
  open,
  vendor,
  saving,
  saveError,
  onClose,
  onSave,
}: LLMVendorModalProps) {
  const [form, setForm] = useState<CreateLLMVendorRequest>(EMPTY_FORM);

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
      });
      return;
    }

    setForm(EMPTY_FORM);
  }, [open, vendor]);

  const handleSubmit = async () => {
    await onSave({
      vendor_name: form.vendor_name.trim(),
      model_name: form.model_name.trim(),
      input_cost_per_million_tokens: form.input_cost_per_million_tokens,
      output_cost_per_million_tokens: form.output_cost_per_million_tokens,
    });
  };

  return (
    <Modal
      open={open}
      onClose={onClose}
      title={vendor ? 'Edit LLM Vendor' : 'Create LLM Vendor'}
      hasUnsavedInput={
        form.vendor_name !== (vendor?.vendor_name ?? '') || form.model_name !== (vendor?.model_name ?? '')
        || form.input_cost_per_million_tokens !== (vendor?.input_cost_per_million_tokens ?? 0)
        || form.output_cost_per_million_tokens !== (vendor?.output_cost_per_million_tokens ?? 0)
      }
    >
      <div className="space-y-4">
        <Select
          label="Vendor"
          tooltip="LiteLLM provider. Requests are sent as <vendor>/<model>."
          value={form.vendor_name}
          onChange={(e) => setForm((current) => ({ ...current, vendor_name: e.target.value }))}
          options={[
            { value: '', label: '-- Select provider --' },
            ...getLiteLLMProviderOptions(vendor?.vendor_name),
          ]}
        />
        <Input
          label="Model"
          placeholder="gpt-4o"
          value={form.model_name}
          onChange={(e) => setForm((current) => ({ ...current, model_name: e.target.value.toLowerCase() }))}
        />
        <div className="grid grid-cols-2 gap-3">
          <Input
            label="Input Cost / 1M Tokens"
            type="number"
            min="0"
            step="0.000001"
            value={form.input_cost_per_million_tokens}
            onChange={(e) => setForm((current) => ({
              ...current,
              input_cost_per_million_tokens: Number(e.target.value),
            }))}
          />
          <Input
            label="Output Cost / 1M Tokens"
            type="number"
            min="0"
            step="0.000001"
            value={form.output_cost_per_million_tokens}
            onChange={(e) => setForm((current) => ({
              ...current,
              output_cost_per_million_tokens: Number(e.target.value),
            }))}
          />
        </div>
        <SaveError text={saveError} />
        <div className="flex justify-end gap-3 pt-2">
          <Button variant="secondary" onClick={onClose}>Cancel</Button>
          <Button
            onClick={handleSubmit}
            disabled={!form.vendor_name.trim() || !form.model_name.trim() || saving}
          >
            {saving ? 'Saving...' : vendor ? 'Update' : 'Create'}
          </Button>
        </div>
      </div>
    </Modal>
  );
}
