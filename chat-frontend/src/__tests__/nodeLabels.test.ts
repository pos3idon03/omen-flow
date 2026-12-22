import { describe, it, expect } from 'vitest';
import { getNodeLabel, getToolLabel, getConfidenceLabel } from '../utils/nodeLabels';

describe('getNodeLabel', () => {
  it('returns exact match for known nodes', () => {
    expect(getNodeLabel('supervisor')).toBe('Coordinating agents...');
    expect(getNodeLabel('retriever')).toBe('Scanning knowledge base...');
    expect(getNodeLabel('router')).toBe('Choosing the next step...');
    expect(getNodeLabel('transformer')).toBe('Running the code step...');
    expect(getNodeLabel('human')).toBe('Waiting for approval...');
  });

  it('returns pattern match for retriever-like names', () => {
    expect(getNodeLabel('my_retriever_v2')).toBe('Scanning knowledge base...');
    expect(getNodeLabel('rag_search_node')).toBe('Retrieving documents...');
  });

  it('returns pattern match for action-like names', () => {
    expect(getNodeLabel('generate_summary')).toBe('Generating response...');
    expect(getNodeLabel('analyze_data')).toBe('Analyzing...');
    expect(getNodeLabel('classify_intent')).toBe('Classifying...');
  });

  it('falls back to capitalized name for unknown nodes', () => {
    expect(getNodeLabel('my_custom_node')).toBe('Processing with My Custom Node...');
    expect(getNodeLabel('special-agent')).toBe('Processing with Special Agent...');
  });
});

describe('getToolLabel', () => {
  it('capitalizes tool names', () => {
    expect(getToolLabel('web_search')).toBe('Web Search');
    expect(getToolLabel('send-mail')).toBe('Send Mail');
  });
});

describe('getConfidenceLabel', () => {
  it('returns high confidence for score >= 0.9', () => {
    const result = getConfidenceLabel(0.95);
    expect(result.label).toBe('High Confidence');
    expect(result.level).toBe('high');
  });

  it('returns medium confidence for 0.6-0.89', () => {
    const result = getConfidenceLabel(0.75);
    expect(result.label).toBe('Medium Confidence');
    expect(result.level).toBe('medium');
  });

  it('returns low confidence for < 0.6', () => {
    const result = getConfidenceLabel(0.3);
    expect(result.label).toBe('Low Confidence');
    expect(result.level).toBe('low');
  });

  it('returns high confidence for exactly 0.9', () => {
    const result = getConfidenceLabel(0.9);
    expect(result.label).toBe('High Confidence');
    expect(result.level).toBe('high');
  });

  it('returns medium confidence for exactly 0.6', () => {
    const result = getConfidenceLabel(0.6);
    expect(result.label).toBe('Medium Confidence');
    expect(result.level).toBe('medium');
  });
});
