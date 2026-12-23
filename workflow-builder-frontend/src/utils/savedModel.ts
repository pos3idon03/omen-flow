import type { LLMConfigResponse, LLMType } from '../types/llm';
import type { InlineLLMConfig } from '../types/node';

interface Model {
  vendor: string;
  name: string;
  address?: string | null;
  /** Known only for a saved configuration. */
  type?: LLMType;
}

/** Whether a model was chosen. Without one the server uses the primary LLM of the system. */
export function hasModel(config?: Partial<InlineLLMConfig> | null): config is InlineLLMConfig {
  return !!(config?.config_id || config?.llm?.name?.trim());
}

/**
 * The model that an agent really uses. With a `config_id` the saved configuration decides, and the copy beside
 * it may be out of date. 'default': none was chosen. 'missing': that configuration was deleted. Null: not known yet.
 */
export function modelOf(
  config: InlineLLMConfig | null | undefined,
  { configs, loaded }: { configs: LLMConfigResponse[]; loaded: boolean },
): Model | 'default' | 'missing' | null {
  if (!hasModel(config)) return 'default';
  if (!config.config_id) return { vendor: config.llm?.vendor_name, name: config.llm?.name, address: config.base_url };
  const saved = configs.find((c) => c.id === config.config_id);
  if (saved) return { vendor: saved.vendor_name, name: saved.name, address: saved.base_url, type: saved.type };
  return loaded ? 'missing' : null;
}
