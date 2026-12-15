import { useEffect } from 'react';
import { useLLMStore } from '../../stores/llmStore';
import type { InlineLLMConfig } from '../../types/node';
import { modelOf } from '../../utils/savedModel';
import BrandIcon from './BrandIcon';
import Button from './Button';

/** The model of an agent or a node, as it is saved now. */
export default function ModelSummary({ config }: { config?: InlineLLMConfig | null }) {
  const { configs, loaded, loading, error, fetchConfigs } = useLLMStore();
  const isSaved = !!config?.config_id;

  useEffect(() => {
    if (isSaved) void fetchConfigs();
  }, [isSaved, fetchConfigs]);

  const model = modelOf(config, { configs, loaded });

  if (model === 'default') {
    return (
      <>
        <p>System default model</p>
        <p className="text-xs text-spotify-lightgray">Uses the primary LLM in Settings.</p>
      </>
    );
  }
  if (model === 'missing') {
    return (
      <p role="status" className="text-spotify-red">
        The saved model configuration does not exist any more. Choose another one.
      </p>
    );
  }
  if (!model) {
    return error && !loading ? (
      <div className="space-y-2">
        <p role="alert" className="text-spotify-red break-words">The model configuration could not be loaded: {error}</p>
        <Button size="sm" variant="secondary" onClick={() => void fetchConfigs()}>Try again</Button>
      </div>
    ) : (
      <p role="status">Loading the model...</p>
    );
  }
  return (
    <>
      <p className="flex items-center gap-2">
        <BrandIcon vendor={String(model.vendor)} size={14} className="shrink-0 opacity-80" />
        {`Vendor: ${model.vendor}`}
      </p>
      <p>{`Model: ${model.name}`}</p>
      {model.address && <p className="break-all">{`Address: ${model.address}`}</p>}
      <p>{`Temperature: ${config?.temperature}`}</p>
      <p>{`Max Tokens: ${config?.max_tokens}`}</p>
    </>
  );
}
