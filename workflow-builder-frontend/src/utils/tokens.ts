interface InputTokens {
  prompt_tokens?: number;
  cached_prompt_tokens?: number;
}

export function formatTokens(n: number): string {
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(1)}M`;
  if (n >= 1_000) return `${(n / 1_000).toFixed(1)}K`;
  return n.toLocaleString();
}

/** Undefined when nothing was read from a cache. Older usage has 0 there, which means that it was not recorded. */
export function cachedShare({ prompt_tokens, cached_prompt_tokens }: InputTokens): string | undefined {
  if (!prompt_tokens || !cached_prompt_tokens) return undefined;
  const percent = Math.round((cached_prompt_tokens / prompt_tokens) * 100);
  return `${percent || '<1'}%`;
}

/** Such as "1.2M (68%)". Undefined in the same cases as `cachedShare`. */
export function cachedTokens(item: InputTokens): string | undefined {
  const share = cachedShare(item);
  return share && `${formatTokens(item.cached_prompt_tokens ?? 0)} (${share})`;
}
