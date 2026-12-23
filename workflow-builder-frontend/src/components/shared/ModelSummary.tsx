import { useEffect } from 'react';
import { useLLMStore } from '../../stores/llmStore';
import type { InlineLLMConfig } from '../../types/node';
import { modelOf } from '../../utils/savedModel';
import { useModelInfo } from '../../hooks/useModelInfo';
import { useCanBuild } from '../../hooks/useRole';
import { useLLMVendorsStore } from '../../stores/llmVendorsStore';
import { mediaOf, mediaValues, priceText, VIDEO_NOT_YET } from '../../utils/mediaModels';
import BrandIcon from './BrandIcon';
import Button from './Button';
import { MediaOptionsText } from './MediaOptionsFields';

/** The model of an agent or a node, as it is saved now. */
export default function ModelSummary({ config }: { config?: InlineLLMConfig | null }) {
  const { configs, loaded, loading, error, fetchConfigs } = useLLMStore();
  const isSaved = !!config?.config_id;

  useEffect(() => {
    if (isSaved) void fetchConfigs();
  }, [isSaved, fetchConfigs]);

  const model = modelOf(config, { configs, loaded });
  const shown = model && typeof model === 'object' ? model : null;
  const media = shown?.type ? mediaOf(shown.type) : config?.media_options ? 'image' : null;
  // Only a builder may ask the server about a model. Everybody else sees what was chosen.
  const { info } = useModelInfo(useCanBuild() && !!shown && !!media, shown?.vendor ?? '', media ?? 'image', shown?.name ?? '');
  const { vendors, fetchVendors } = useLLMVendorsStore();
  useEffect(() => {
    if (media) void fetchVendors();
  }, [media, fetchVendors]);

  if (model === 'default') {
    return (
      <>
        <p>System default model</p>
        <p className="text-xs text-ink-subtle">Uses the primary LLM in Settings.</p>
      </>
    );
  }
  if (model === 'missing') {
    return (
      <p role="status" className="text-danger">
        The saved model configuration does not exist any more. Choose another one.
      </p>
    );
  }
  if (!model) {
    return error && !loading ? (
      <div className="space-y-2">
        <p role="alert" className="text-danger break-words">The model configuration could not be loaded: {error}</p>
        <Button size="sm" variant="secondary" onClick={() => void fetchConfigs()}>Try again</Button>
      </div>
    ) : (
      <p role="status">Loading the model...</p>
    );
  }
  // What was saved is shown even for a vendor without options, because it is what the server gets.
  const options = info?.found ? mediaValues(info, config?.media_options) : config?.media_options ?? {};
  const entry = vendors.find((v) => v.vendor_name === model.vendor && v.model_name === model.name);
  const price = media && priceText(media, info, options, entry?.price_per_unit);
  return (
    <>
      <p className="flex items-center gap-2">
        <BrandIcon vendor={String(model.vendor)} size={14} className="shrink-0 opacity-80" />
        {`Vendor: ${model.vendor}`}
      </p>
      <p>{`Model: ${model.name}`}</p>
      {model.address && <p className="break-all">{`Address: ${model.address}`}</p>}
      {media ? (
        <>
          <MediaOptionsText options={options} isComplete={!!info?.found} />
          {price && <p>{price}</p>}
        </>
      ) : (
        <>
          <p>{`Temperature: ${config?.temperature}`}</p>
          <p>{`Max Tokens: ${config?.max_tokens}`}</p>
        </>
      )}
      {model.type === 'video' && <p className="text-danger">{VIDEO_NOT_YET}</p>}
    </>
  );
}
