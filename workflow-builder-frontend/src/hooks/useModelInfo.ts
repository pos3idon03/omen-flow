import { useEffect, useState } from 'react';
import { getModelInfo } from '../api/llmVendors';
import type { Modality, ModelInfo } from '../types/llmVendors';

/** Long enough to type on in a model name without a request per letter. */
const TYPING_PAUSE_MS = 400;

/**
 * What the provider says about a model. `info` is undefined until there is an answer for this very vendor, modality
 * and model, and null when the lookup failed.
 */
export function useModelInfo(active: boolean, vendor: string, modality: Modality, model: string) {
  const [attempt, setAttempt] = useState(0);
  const key = `${attempt}/${modality}/${vendor}/${model}`;
  const [answer, setAnswer] = useState<{ key: string; info: ModelInfo | null }>();

  useEffect(() => {
    if (!active || !vendor || !model) return;
    let current = true;
    const keep = (info: ModelInfo | null) => {
      if (current) setAnswer({ key, info });
    };
    const timer = setTimeout(() => {
      getModelInfo(vendor, modality, model).then(keep, () => keep(null));
    }, TYPING_PAUSE_MS);
    return () => {
      current = false;
      clearTimeout(timer);
    };
  }, [active, vendor, modality, model, key]);

  return {
    info: answer?.key === key ? answer.info : undefined,
    retry: () => setAttempt((n) => n + 1),
  };
}
