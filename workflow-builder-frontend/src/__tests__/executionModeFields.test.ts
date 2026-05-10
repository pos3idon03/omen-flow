import { describe, it, expect } from 'vitest';
import { isFieldVisible } from '../utils/executionModeFields';
import type { ConfigFieldKey } from '../utils/executionModeFields';
import type { ExecutionMode } from '../types/node';

const ALL_FIELDS: ConfigFieldKey[] = [
  'output_format',
  'capability',
  'max_iterations',
  'max_tool_rounds',
  'tool_timeout',
  'max_tool_result_chars',
  'max_llm_retries',
  'summary_max_len',
  'parallel_tool_calls',
  'strategy',
  'pdf_ocr_mode',
];

const TOOL_LOOP_FIELDS: ConfigFieldKey[] = [
  'max_tool_rounds',
  'tool_timeout',
  'max_tool_result_chars',
  'max_llm_retries',
  'parallel_tool_calls',
];

const ALWAYS_VISIBLE: ConfigFieldKey[] = [
  'output_format',
  'capability',
  'summary_max_len',
  'strategy',
  'pdf_ocr_mode',
];

describe('isFieldVisible', () => {
  describe('solo mode shows all fields', () => {
    it.each(ALL_FIELDS)('%s is visible', (field) => {
      expect(isFieldVisible('solo', field)).toBe(true);
    });
  });

  describe('plan_execute mode shows all fields', () => {
    it.each(ALL_FIELDS)('%s is visible', (field) => {
      expect(isFieldVisible('plan_execute', field)).toBe(true);
    });
  });

  describe('crew mode shows all fields', () => {
    it.each(ALL_FIELDS)('%s is visible', (field) => {
      expect(isFieldVisible('crew', field)).toBe(true);
    });
  });

  describe('deep_agent mode', () => {
    it.each(ALWAYS_VISIBLE)('%s is visible', (field) => {
      expect(isFieldVisible('deep_agent', field)).toBe(true);
    });

    it('max_iterations is visible', () => {
      expect(isFieldVisible('deep_agent', 'max_iterations')).toBe(true);
    });

    it.each(TOOL_LOOP_FIELDS)('%s is hidden', (field) => {
      expect(isFieldVisible('deep_agent', field)).toBe(false);
    });
  });

  describe('debate mode', () => {
    it.each(ALWAYS_VISIBLE)('%s is visible', (field) => {
      expect(isFieldVisible('debate', field)).toBe(true);
    });

    it('max_iterations is hidden', () => {
      expect(isFieldVisible('debate', 'max_iterations')).toBe(false);
    });

    it.each(TOOL_LOOP_FIELDS)('%s is hidden', (field) => {
      expect(isFieldVisible('debate', field)).toBe(false);
    });
  });

  describe('full visibility matrix', () => {
    const matrix: [ExecutionMode, ConfigFieldKey, boolean][] = [
      ['solo', 'output_format', true],
      ['solo', 'capability', true],
      ['solo', 'max_iterations', true],
      ['solo', 'max_tool_rounds', true],
      ['solo', 'tool_timeout', true],
      ['solo', 'max_tool_result_chars', true],
      ['solo', 'max_llm_retries', true],
      ['solo', 'summary_max_len', true],
      ['solo', 'parallel_tool_calls', true],
      ['solo', 'strategy', true],
      ['solo', 'pdf_ocr_mode', true],

      ['plan_execute', 'output_format', true],
      ['plan_execute', 'capability', true],
      ['plan_execute', 'max_iterations', true],
      ['plan_execute', 'max_tool_rounds', true],
      ['plan_execute', 'parallel_tool_calls', true],

      ['crew', 'output_format', true],
      ['crew', 'capability', true],
      ['crew', 'max_iterations', true],
      ['crew', 'max_tool_rounds', true],
      ['crew', 'parallel_tool_calls', true],

      ['deep_agent', 'output_format', true],
      ['deep_agent', 'capability', true],
      ['deep_agent', 'max_iterations', true],
      ['deep_agent', 'max_tool_rounds', false],
      ['deep_agent', 'tool_timeout', false],
      ['deep_agent', 'max_tool_result_chars', false],
      ['deep_agent', 'max_llm_retries', false],
      ['deep_agent', 'summary_max_len', true],
      ['deep_agent', 'parallel_tool_calls', false],
      ['deep_agent', 'strategy', true],
      ['deep_agent', 'pdf_ocr_mode', true],

      ['debate', 'output_format', true],
      ['debate', 'capability', true],
      ['debate', 'max_iterations', false],
      ['debate', 'max_tool_rounds', false],
      ['debate', 'tool_timeout', false],
      ['debate', 'max_tool_result_chars', false],
      ['debate', 'max_llm_retries', false],
      ['debate', 'summary_max_len', true],
      ['debate', 'parallel_tool_calls', false],
      ['debate', 'strategy', true],
      ['debate', 'pdf_ocr_mode', true],
    ];

    it.each(matrix)(
      '%s / %s should be %s',
      (mode, field, expected) => {
        expect(isFieldVisible(mode, field)).toBe(expected);
      },
    );
  });
});
