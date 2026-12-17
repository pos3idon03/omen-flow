/**
 * Chat-capable providers supported by LiteLLM / ChatLiteLLM.
 *
 * `value` is the LiteLLM provider prefix: the backend builds the model string
 * as `${vendor_name}/${model_name}` (see llm_provider._extract_model_string),
 * so it must match a value in `litellm.provider_list` exactly. TypeSafe is the exception: the backend asks
 * its System One API itself (app/features/decisions), not through LiteLLM.
 */
export const LITELLM_PROVIDERS: { value: string; label: string }[] = [
  { value: 'anthropic', label: 'Anthropic' },
  { value: 'openai', label: 'OpenAI' },
  { value: 'openrouter', label: 'OpenRouter' },
  { value: 'gemini', label: 'Google AI Studio (Gemini)' },
  { value: 'vertex_ai', label: 'Google Vertex AI' },
  { value: 'azure', label: 'Azure OpenAI' },
  { value: 'azure_ai', label: 'Azure AI Foundry' },
  { value: 'bedrock', label: 'AWS Bedrock' },
  { value: 'mistral', label: 'Mistral AI' },
  { value: 'codestral', label: 'Mistral Codestral' },
  { value: 'cohere_chat', label: 'Cohere' },
  { value: 'groq', label: 'Groq' },
  { value: 'deepseek', label: 'DeepSeek' },
  { value: 'xai', label: 'xAI (Grok)' },
  { value: 'perplexity', label: 'Perplexity' },
  { value: 'together_ai', label: 'Together AI' },
  { value: 'fireworks_ai', label: 'Fireworks AI' },
  { value: 'deepinfra', label: 'DeepInfra' },
  { value: 'cerebras', label: 'Cerebras' },
  { value: 'sambanova', label: 'SambaNova' },
  { value: 'nvidia_nim', label: 'NVIDIA NIM' },
  { value: 'huggingface', label: 'Hugging Face' },
  { value: 'replicate', label: 'Replicate' },
  { value: 'watsonx', label: 'IBM watsonx' },
  { value: 'databricks', label: 'Databricks' },
  { value: 'cloudflare', label: 'Cloudflare Workers AI' },
  { value: 'dashscope', label: 'Alibaba DashScope (Qwen)' },
  { value: 'moonshot', label: 'Moonshot AI (Kimi)' },
  { value: 'ai21_chat', label: 'AI21' },
  { value: 'ollama_chat', label: 'Ollama (chat)' },
  { value: 'ollama', label: 'Ollama' },
  { value: 'lm_studio', label: 'LM Studio' },
  { value: 'hosted_vllm', label: 'vLLM (self-hosted)' },
  { value: 'litellm_proxy', label: 'LiteLLM Proxy' },
  { value: 'openai_like', label: 'OpenAI-compatible endpoint' },
  { value: 'typesafe', label: 'TypeSafe (Jev, System One API)' },
];

/** Provider dropdown options, keeping an unlisted current value selectable. */
export function getLiteLLMProviderOptions(
  currentValue?: string,
): { value: string; label: string }[] {
  const current = currentValue?.trim().toLowerCase();
  if (current && !LITELLM_PROVIDERS.some((p) => p.value === current)) {
    return [...LITELLM_PROVIDERS, { value: current, label: `${current} (custom)` }];
  }
  return LITELLM_PROVIDERS;
}
