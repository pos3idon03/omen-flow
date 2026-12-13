import type { LLMConfigResponse } from '../types/llm';

/** As the server compares two addresses. Without one, the vendor's own address is used. */
export const asAddress = (url?: string | null) => (url ?? '').trim().replace(/\/+$/, '');

/** Whether the key saved in `config` is also for this vendor at this address. */
export function keyFits(config: LLMConfigResponse, vendorName: string, baseUrl: string): boolean {
  return config.vendor_name.toLowerCase() === vendorName.toLowerCase()
    && asAddress(config.base_url) === asAddress(baseUrl);
}

/** The choices for a key to copy: the server refuses one from another address. */
export function keyOptions(configs: LLMConfigResponse[], vendorName: string, baseUrl: string) {
  return configs
    .filter((c) => c.has_api_key && keyFits(c, vendorName, baseUrl))
    .map((c) => ({
      value: c.id,
      label: `${c.vendor_name} / ${c.name}${c.notes ? ` — ${c.notes.slice(0, 40)}` : ''}`,
    }));
}
