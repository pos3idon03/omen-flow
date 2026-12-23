import type { ModelInfo } from '../types/llmVendors';

/** Answers of GET /llm/vendors/model-info. */
export const IMAGE_INFO: ModelInfo = {
  found: true,
  actual_modality: 'image',
  allowed_types: ['image_generation'],
  input_cost_per_million_tokens: null,
  output_cost_per_million_tokens: null,
  options: [
    { name: 'resolution', values: ['1K', '2K'], default: '1K' },
    { name: 'quality', values: ['low', 'high'], default: 'low' },
  ],
  prices: [
    { usd: 0.01125, unit: 'image', when: { resolution: '1K', quality: 'low' } },
    { usd: 0.0225, unit: 'image', when: { resolution: '2K', quality: 'low' } },
  ],
};

export const VIDEO_INFO: ModelInfo = {
  ...IMAGE_INFO,
  actual_modality: 'video',
  allowed_types: ['video'],
  options: [
    { name: 'duration', values: [5, 6], default: 5 },
    { name: 'generate_audio', values: [false, true], default: false },
  ],
  prices: [
    { usd: 0.07, unit: 'second', when: { generate_audio: false } },
    { usd: 0.1, unit: 'second', when: { generate_audio: true } },
  ],
};

/** A video model whose sound cannot be chosen. */
export const VIDEO_INFO_NO_SOUND: ModelInfo = {
  ...VIDEO_INFO,
  options: VIDEO_INFO.options.filter((o) => o.name !== 'generate_audio'),
  prices: [{ usd: 0.1, unit: 'second', when: {} }],
};

export const CHAT_INFO: ModelInfo = {
  found: true, actual_modality: 'chat', allowed_types: ['read_only', 'reasoning', 'vision', 'code', 'action'],
  input_cost_per_million_tokens: null, output_cost_per_million_tokens: null, options: [], prices: [],
};
