import { useEffect, useState } from 'react';
import { getLLMVendorPrice } from '../api/llmVendors';
import type { LLMVendorPrice } from '../types/llmVendors';

/** Long enough to type on in a model name without a request per letter. */
const TYPING_PAUSE_MS = 400;

/**
 * LiteLLM's price of a model. Undefined until there is an answer for this very vendor and model,
 * null when the lookup failed.
 */
export function useLLMVendorPrice(active: boolean, vendor: string, model: string): LLMVendorPrice | null | undefined {
  const key = `${vendor}/${model}`;
  const [answer, setAnswer] = useState<{ key: string; price: LLMVendorPrice | null }>();

  useEffect(() => {
    if (!active || !vendor || !model) return;
    let current = true;
    const keep = (price: LLMVendorPrice | null) => {
      if (current) setAnswer({ key, price });
    };
    const timer = setTimeout(() => {
      getLLMVendorPrice(vendor, model).then(keep, () => keep(null));
    }, TYPING_PAUSE_MS);
    return () => {
      current = false;
      clearTimeout(timer);
    };
  }, [active, vendor, model, key]);

  return answer?.key === key ? answer.price : undefined;
}
