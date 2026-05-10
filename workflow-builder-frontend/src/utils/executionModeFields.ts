import type { ExecutionMode } from '../types/node';

export type ConfigFieldKey =
  | 'output_format'
  | 'capability'
  | 'max_iterations'
  | 'max_tool_rounds'
  | 'tool_timeout'
  | 'max_tool_result_chars'
  | 'max_llm_retries'
  | 'summary_max_len'
  | 'parallel_tool_calls'
  | 'strategy'
  | 'pdf_ocr_mode';

const TOOL_LOOP_FIELDS: ReadonlySet<ConfigFieldKey> = new Set([
  'max_tool_rounds',
  'tool_timeout',
  'max_tool_result_chars',
  'max_llm_retries',
  'parallel_tool_calls',
]);

const HIDDEN_BY_MODE: Record<string, ReadonlySet<ConfigFieldKey>> = {
  deep_agent: TOOL_LOOP_FIELDS,
  debate: new Set([...TOOL_LOOP_FIELDS, 'max_iterations']),
};

/**
 * Whether a config field should be visible for the given execution mode.
 *
 * - solo / plan_execute / crew: all fields visible
 * - deep_agent: hides tool-loop fields (managed internally by the SDK)
 * - debate: hides tool-loop fields + max_iterations (no tool calls or iteration loop)
 */
export function isFieldVisible(
  mode: ExecutionMode,
  field: ConfigFieldKey,
): boolean {
  const hidden = HIDDEN_BY_MODE[mode];
  if (!hidden) return true;
  return !hidden.has(field);
}
