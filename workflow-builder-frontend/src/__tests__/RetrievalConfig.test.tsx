import { describe, it, expect } from 'vitest';
import type { RAGStoreConfig } from '../types/rag';

const DEFAULT_RETRIEVAL: RAGStoreConfig['retrieval'] = {
  use_keyword_search: false,
  use_multi_query: false,
  multi_query_count: 3,
  use_reranking: false,
  rrf_constant: 60,
};

function initRetrievalConfig(
  overrides?: Partial<RAGStoreConfig['retrieval']>,
): RAGStoreConfig['retrieval'] {
  return { ...DEFAULT_RETRIEVAL, ...overrides };
}

function updateRetrieval(
  cfg: RAGStoreConfig['retrieval'],
  key: string,
  value: unknown,
): RAGStoreConfig['retrieval'] {
  return { ...cfg, [key]: value };
}

describe('Retrieval config defaults', () => {
  it('all search enhancements are disabled by default', () => {
    const cfg = initRetrievalConfig();
    expect(cfg.use_keyword_search).toBe(false);
    expect(cfg.use_multi_query).toBe(false);
    expect(cfg.use_reranking).toBe(false);
  });

  it('multi_query_count defaults to 3', () => {
    const cfg = initRetrievalConfig();
    expect(cfg.multi_query_count).toBe(3);
  });

  it('rrf_constant defaults to 60', () => {
    const cfg = initRetrievalConfig();
    expect(cfg.rrf_constant).toBe(60);
  });
});

describe('Retrieval config toggling', () => {
  it('enables keyword search', () => {
    const cfg = updateRetrieval(initRetrievalConfig(), 'use_keyword_search', true);
    expect(cfg.use_keyword_search).toBe(true);
    expect(cfg.use_multi_query).toBe(false);
    expect(cfg.use_reranking).toBe(false);
  });

  it('enables multi-query', () => {
    const cfg = updateRetrieval(initRetrievalConfig(), 'use_multi_query', true);
    expect(cfg.use_multi_query).toBe(true);
  });

  it('enables reranking', () => {
    const cfg = updateRetrieval(initRetrievalConfig(), 'use_reranking', true);
    expect(cfg.use_reranking).toBe(true);
  });

  it('enables all at once via overrides', () => {
    const cfg = initRetrievalConfig({
      use_keyword_search: true,
      use_multi_query: true,
      use_reranking: true,
    });
    expect(cfg.use_keyword_search).toBe(true);
    expect(cfg.use_multi_query).toBe(true);
    expect(cfg.use_reranking).toBe(true);
  });
});

describe('Retrieval numeric parameters', () => {
  it('updates multi_query_count', () => {
    const cfg = updateRetrieval(initRetrievalConfig(), 'multi_query_count', 5);
    expect(cfg.multi_query_count).toBe(5);
  });

  it('updates rrf_constant', () => {
    const cfg = updateRetrieval(initRetrievalConfig(), 'rrf_constant', 40);
    expect(cfg.rrf_constant).toBe(40);
  });

  it('preserves other fields when updating one', () => {
    let cfg = initRetrievalConfig({ use_keyword_search: true });
    cfg = updateRetrieval(cfg, 'rrf_constant', 80);
    expect(cfg.use_keyword_search).toBe(true);
    expect(cfg.rrf_constant).toBe(80);
    expect(cfg.multi_query_count).toBe(3);
  });
});

describe('Retrieval config merge with store defaults', () => {
  it('merges partial store config with defaults', () => {
    const storeConfig: Partial<RAGStoreConfig['retrieval']> = {
      use_keyword_search: true,
      rrf_constant: 45,
    };
    const merged = initRetrievalConfig(storeConfig);
    expect(merged.use_keyword_search).toBe(true);
    expect(merged.rrf_constant).toBe(45);
    expect(merged.use_multi_query).toBe(false);
    expect(merged.use_reranking).toBe(false);
    expect(merged.multi_query_count).toBe(3);
  });

  it('uses all defaults when store has no retrieval config', () => {
    const merged = initRetrievalConfig(undefined);
    expect(merged).toEqual(DEFAULT_RETRIEVAL);
  });
});
