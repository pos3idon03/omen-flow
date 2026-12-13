import type { LLMConfigResponse } from '../types/llm';
import type { InlineLLMConfig } from '../types/node';

interface Model {
  vendor: string;
  name: string;
  address?: string | null;
}

/**
 * The model that an agent really uses. With a `config_id` the saved configuration decides, and the copy beside
 * it may be out of date. 'missing': that configuration was deleted. Null: not known yet.
 */
export function modelOf(
  config: InlineLLMConfig,
  { configs, loaded }: { configs: LLMConfigResponse[]; loaded: boolean },
): Model | 'missing' | null {
  if (!config.config_id) return { vendor: config.llm?.vendor_name, name: config.llm?.name, address: config.base_url };
  const saved = configs.find((c) => c.id === config.config_id);
  if (saved) return { vendor: saved.vendor_name, name: saved.name, address: saved.base_url };
  return loaded ? 'missing' : null;
}
