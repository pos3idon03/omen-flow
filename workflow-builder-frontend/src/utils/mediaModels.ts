import type { LLMConfigResponse, LLMType } from '../types/llm';
import type { InlineLLMConfig } from '../types/node';
import type { MediaOptions, MediaValue, ModelInfo, ModelOption } from '../types/llmVendors';

export type MediaModality = 'image' | 'video';

export const MEDIA_OPTION_LABELS: Record<keyof MediaOptions, string> = {
  resolution: 'Resolution',
  aspect_ratio: 'Aspect ratio',
  quality: 'Quality',
  output_format: 'Format',
  duration: 'Length in seconds',
  generate_audio: 'Sound',
};

/** What a config of this type makes. Null: it makes no image or video, so it is paid per token. */
export function mediaOf(type?: LLMType): MediaModality | null {
  if (type === 'image_generation') return 'image';
  return type === 'video' ? 'video' : null;
}

/** What an agent or a step makes. Without a `config_id` the server finds the saved one by its name. */
export function mediaMadeBy(config: InlineLLMConfig | undefined, configs: LLMConfigResponse[]): MediaModality | null {
  if (!config) return null;
  const { config_id, llm, media_options } = config;
  const saved = configs.find((c) => mediaOf(c.type)
    && (config_id ? c.id === config_id : c.vendor_name === llm?.vendor_name && c.name === llm?.name));
  return mediaOf(saved?.type) ?? (media_options ? 'image' : null);
}

export const makesMedia = (config: InlineLLMConfig | undefined, configs: LLMConfigResponse[]) => !!mediaMadeBy(config, configs);

export const valueText = (value: MediaValue) => (typeof value === 'boolean' ? (value ? 'On' : 'Off') : String(value));

export const usd = (amount: number) =>
  `$${amount.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 6 })}`;

/** The defaults of the model with what was chosen over them. What was chosen stays as it is until the model is known. */
export function mediaValues(info: ModelInfo | null | undefined, chosen: MediaOptions = {}): MediaOptions {
  if (info?.has_list === false) return {};
  if (!info?.found) return chosen;
  return Object.fromEntries(info.options.map((o) => [o.name, chosen[o.name] ?? o.default]));
}

/** Only what differs from the defaults: an option that is left out means the default. */
export function optionsToSave(info: ModelInfo | null | undefined, chosen: MediaOptions): MediaOptions {
  const values = mediaValues(info, chosen);
  if (!info?.found) return values;
  return Object.fromEntries(info.options.filter((o) => values[o.name] !== o.default).map((o) => [o.name, values[o.name]]));
}

/** The options whose value the model does not offer (any more). */
export function invalidOptions(info: ModelInfo | null | undefined, values: MediaOptions): ModelOption[] {
  if (!info?.found) return [];
  return info.options.filter((o) => !o.values.includes(values[o.name] ?? o.default));
}

/** What one image or video costs with these options. Null: not known. */
export function priceText(
  media: MediaModality,
  info: ModelInfo | null | undefined,
  values: MediaOptions,
  entryPrice?: number | null,
): string | null {
  const fits = info?.prices.find((p) => Object.entries(p.when).every(([name, v]) => values[name as keyof MediaOptions] === v));
  const price = info?.prices.length ? fits?.usd : entryPrice;
  if (price == null) return null;
  if (media === 'image') return `About ${usd(price)} per image`;
  return values.duration ? `About ${usd(price * values.duration)} per video` : `About ${usd(price)} per second`;
}
