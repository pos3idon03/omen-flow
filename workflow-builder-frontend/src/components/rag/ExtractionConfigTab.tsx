import { useState, useEffect } from 'react';
import type { RAGStoreDetail, RAGStoreConfig, RAGStoreMode } from '../../types/rag';
import { useLLMStore } from '../../stores/llmStore';
import { useCanBuild } from '../../hooks/useRole';
import Button from '../shared/Button';
import Input from '../shared/Input';
import Select from '../shared/Select';
import NeedsBuilderRole from '../shared/NeedsBuilderRole';
import SaveError from '../shared/SaveError';
import { Save, Play, X, Plus, Square } from 'lucide-react';
import InfoTooltip from '../shared/InfoTooltip';

interface Props {
  store: RAGStoreDetail;
  mode?: RAGStoreMode;
  /** Rejects with the sentence of the server when the configuration is refused. */
  onSave: (config: Record<string, unknown>) => Promise<void>;
  onExtract: () => Promise<void>;
  onCancel: () => Promise<void>;
  saving: boolean;
}

const NONE_VALUE = '__none__';

/** A sentence for a size that the server would refuse. */
const wrongSize = (name: string, value: number, min: number) =>
  Number.isInteger(value) && value >= min ? '' : `The ${name} must be a whole number of at least ${min}.`;

const DEFAULT_CONFIG: RAGStoreConfig = {
  chunking: { strategy: 'fixed', chunk_size: 1000, chunk_overlap: 100, semantic_threshold: 0.85 },
  ontology: {
    entity_types: ['Person', 'Organization', 'Location'],
    relationship_types: ['WORKS_AT', 'LOCATED_IN', 'RELATED_TO'],
    custom_schema: {},
  },
  preprocessing: { clean_whitespace: true, remove_stop_words: false, ocr_images: false },
  extraction_llm_model: '',
  embedding_model: '',
  evaluator_llm_model: null,
  synthetic_llm_model: null,
  retrieval: {
    use_keyword_search: false,
    use_multi_query: false,
    multi_query_count: 3,
    multi_query_llm_model: null,
    use_reranking: false,
    rerank_llm_model: null,
    rrf_constant: 60,
  },
};

export default function ExtractionConfigTab({ store, mode = 'graph', onSave, onExtract, onCancel, saving }: Props) {
  const isGraph = mode === 'graph';
  const canBuild = useCanBuild();
  const [config, setConfig] = useState<RAGStoreConfig>(DEFAULT_CONFIG);
  const [newEntity, setNewEntity] = useState('');
  const [newRelation, setNewRelation] = useState('');
  const [extracting, setExtracting] = useState(false);
  const [cancelling, setCancelling] = useState(false);
  const [saveError, setSaveError] = useState('');
  /** Whether a size was left or a save was tried: not before that is a wrong size called wrong. */
  const [checked, setChecked] = useState(false);

  const llmConfigs = useLLMStore((s) => s.configs);
  const fetchLLMConfigs = useLLMStore((s) => s.fetchConfigs);

  useEffect(() => { fetchLLMConfigs(); }, [fetchLLMConfigs]);

  const embeddingModels = llmConfigs.filter((c) => c.type === 'embedding');
  const extractionModels = llmConfigs.filter((c) => c.type !== 'embedding');

  const toLitellmId = (c: { vendor_name: string; name: string }) =>
    `${c.vendor_name}/${c.name}`;

  useEffect(() => {
    if (!store.config) return;

    const raw = store.config as RAGStoreConfig & { llm_model?: string; evaluator_model?: string };

    const base: RAGStoreConfig = {
      ...DEFAULT_CONFIG,
      ...raw,
      extraction_llm_model: raw.extraction_llm_model || raw.llm_model || DEFAULT_CONFIG.extraction_llm_model,
      evaluator_llm_model: raw.evaluator_llm_model ?? raw.evaluator_model ?? DEFAULT_CONFIG.evaluator_llm_model,
      chunking: { ...DEFAULT_CONFIG.chunking, ...raw.chunking },
      ontology: { ...DEFAULT_CONFIG.ontology, ...raw.ontology },
      preprocessing: { ...DEFAULT_CONFIG.preprocessing, ...raw.preprocessing },
      retrieval: { ...DEFAULT_CONFIG.retrieval, ...raw.retrieval },
    };

    if (llmConfigs.length > 0) {
      const embOpts = llmConfigs.filter((c) => c.type === 'embedding');
      if (embOpts.length > 0) {
        const embIds = embOpts.map(toLitellmId);
        if (!base.embedding_model || !embIds.includes(base.embedding_model)) {
          base.embedding_model = embIds[0];
        }
      }

      const llmOpts = llmConfigs.filter((c) => c.type !== 'embedding');
      if (llmOpts.length > 0) {
        const llmIds = llmOpts.map(toLitellmId);
        if (!base.extraction_llm_model || !llmIds.includes(base.extraction_llm_model)) {
          base.extraction_llm_model = llmIds[0];
        }
      }
    }

    setConfig(base);
  }, [store.config, llmConfigs]);

  const updateChunking = (key: string, value: unknown) => {
    setConfig((prev) => ({
      ...prev,
      chunking: { ...prev.chunking, [key]: value },
    }));
  };

  const updatePreprocessing = (key: string, value: boolean) => {
    setConfig((prev) => ({
      ...prev,
      preprocessing: { ...prev.preprocessing, [key]: value },
    }));
  };

  const updateRetrieval = (key: string, value: unknown) => {
    setConfig((prev) => ({
      ...prev,
      retrieval: { ...prev.retrieval, [key]: value },
    }));
  };

  const addEntity = () => {
    if (!newEntity.trim()) return;
    setConfig((prev) => ({
      ...prev,
      ontology: {
        ...prev.ontology,
        entity_types: [...prev.ontology.entity_types, newEntity.trim()],
      },
    }));
    setNewEntity('');
  };

  const removeEntity = (idx: number) => {
    setConfig((prev) => ({
      ...prev,
      ontology: {
        ...prev.ontology,
        entity_types: prev.ontology.entity_types.filter((_, i) => i !== idx),
      },
    }));
  };

  const addRelation = () => {
    if (!newRelation.trim()) return;
    setConfig((prev) => ({
      ...prev,
      ontology: {
        ...prev.ontology,
        relationship_types: [...prev.ontology.relationship_types, newRelation.trim().toUpperCase()],
      },
    }));
    setNewRelation('');
  };

  const removeRelation = (idx: number) => {
    setConfig((prev) => ({
      ...prev,
      ontology: {
        ...prev.ontology,
        relationship_types: prev.ontology.relationship_types.filter((_, i) => i !== idx),
      },
    }));
  };

  const sizeError = wrongSize('chunk size', config.chunking.chunk_size, 1);
  const overlapError = wrongSize('overlap', config.chunking.chunk_overlap, 0);

  /** Resolves to whether the configuration is saved. */
  const handleSave = async (): Promise<boolean> => {
    setChecked(true);
    setSaveError('');
    if (sizeError || overlapError) {
      // The fields are far above the buttons.
      document.getElementById(sizeError ? 'chunk-size' : 'chunk-overlap')?.focus();
      return false;
    }
    try {
      await onSave(config as unknown as Record<string, unknown>);
      return true;
    } catch (err) {
      setSaveError((err as Error).message);
      return false;
    }
  };

  const handleExtract = async () => {
    setExtracting(true);
    try {
      if (await handleSave()) await onExtract();
    } finally {
      setExtracting(false);
    }
  };

  const handleCancel = async () => {
    setCancelling(true);
    try {
      await onCancel();
    } finally {
      setCancelling(false);
    }
  };

  return (
    <fieldset disabled={!canBuild} className="min-w-0 space-y-8 max-w-3xl">
      {!canBuild && <NeedsBuilderRole />}

      {/* Chunking */}
      <section>
        <h3 className="text-lg font-semibold text-spotify-white mb-4">Chunking Strategy</h3>
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
          <Select
            label="Strategy"
            tooltip={"Section-aware splits on structural boundaries (headers, articles, chapters) and sub-splits large sections semantically.\nSemantic groups sentences by meaning similarity, producing more coherent chunks.\nFixed-size splits text into equal chunks with overlap for context continuity."}
            value={config.chunking.strategy}
            onChange={(e) => updateChunking('strategy', e.target.value)}
            options={[
              { value: 'section', label: 'Section-aware (recommended)' },
              { value: 'semantic', label: 'Semantic (sentence similarity)' },
              { value: 'fixed', label: 'Fixed-size (token count + overlap)' },
            ]}
          />
          <div className="space-y-1.5">
            <Input
              id="chunk-size"
              label="Chunk Size (characters)"
              tooltip={"Maximum number of characters per chunk.\nSmaller chunks (200-500) give precise retrieval but lose context.\nLarger chunks (1000-2000) preserve context but may dilute relevance.\nRecommended: 500-1000 for most use cases."}
              type="number"
              value={config.chunking.chunk_size}
              onChange={(e) => updateChunking('chunk_size', Number(e.target.value))}
              onBlur={() => setChecked(true)}
              aria-invalid={checked && !!sizeError}
              aria-describedby="chunk-size-error"
            />
            <div id="chunk-size-error"><SaveError text={checked ? sizeError : ''} /></div>
          </div>
          {(config.chunking.strategy === 'fixed' || overlapError) && (
            <div className="space-y-1.5">
              <Input
                id="chunk-overlap"
                label="Overlap (characters)"
                tooltip={"Number of characters shared between consecutive chunks.\nOverlap prevents information loss at chunk boundaries.\nTypically 10-20% of chunk size works well.\nHigher overlap improves continuity but increases storage."}
                type="number"
                value={config.chunking.chunk_overlap}
                onChange={(e) => updateChunking('chunk_overlap', Number(e.target.value))}
                onBlur={() => setChecked(true)}
                aria-invalid={checked && !!overlapError}
                aria-describedby="chunk-overlap-error"
              />
              <div id="chunk-overlap-error"><SaveError text={checked ? overlapError : ''} /></div>
            </div>
          )}
          {config.chunking.strategy === 'semantic' && (
            <Input
              label="Similarity Threshold"
              tooltip={"Minimum cosine similarity (0-1) for sentences to be grouped in the same chunk.\nHigher values (0.9+) create tighter, topic-focused chunks.\nLower values (0.7-0.8) allow broader grouping.\nRecommended: 0.80-0.90 for balanced results."}
              type="number"
              step="0.05"
              min="0"
              max="1"
              value={config.chunking.semantic_threshold}
              onChange={(e) => updateChunking('semantic_threshold', Number(e.target.value))}
            />
          )}
        </div>
      </section>

      {/* Preprocessing */}
      <section>
        <h3 className="text-lg font-semibold text-spotify-white mb-4">Preprocessing</h3>
        <div className="flex flex-wrap gap-4">
          {([
            { key: 'clean_whitespace' as const, label: 'Clean Whitespace', tooltip: 'Normalizes excessive whitespace, tabs, and newlines.\nImproves chunking quality by removing formatting artifacts.\nRecommended for most document types.' },
            { key: 'remove_stop_words' as const, label: 'Remove Stop Words', tooltip: 'Strips common words (the, is, at) before indexing.\nCan improve keyword search precision.\nMay reduce readability of extracted text.' },
            { key: 'ocr_images' as const, label: 'OCR Images', tooltip: 'Extracts text from embedded images using OCR.\nUseful for scanned PDFs or image-heavy documents.\nAdds processing time per document.' },
          ]).map(({ key, label, tooltip }) => (
            <label key={key} className="flex items-center gap-2 text-sm text-spotify-silver cursor-pointer">
              <input
                type="checkbox"
                checked={config.preprocessing[key]}
                onChange={(e) => updatePreprocessing(key, e.target.checked)}
                className="w-4 h-4 accent-spotify-green"
              />
              {label}
              <InfoTooltip text={tooltip} />
            </label>
          ))}
        </div>
      </section>

      {/* Ontology -- graph mode only */}
      {isGraph && <section>
        <h3 className="text-lg font-semibold text-spotify-white mb-4">Entity Extraction Schema</h3>

        <div className="mb-4">
          <label className="text-sm text-spotify-silver font-medium mb-2 inline-flex items-center">
            Entity Types
            <InfoTooltip text={"Categories of named entities to extract from documents.\nDefine the types relevant to your domain (e.g. Person, Organization).\nThe extraction model will identify and tag entities matching these types.\nMore specific types yield higher precision; broader types increase recall."} />
          </label>
          <div className="flex flex-wrap gap-2 mb-2">
            {config.ontology.entity_types.map((entity, idx) => (
              <span
                key={entity}
                className="flex items-center gap-1 bg-spotify-gray px-3 py-1 rounded-full text-xs text-spotify-white"
              >
                {entity}
                {canBuild && (
                  <button aria-label={`Remove ${entity}`} onClick={() => removeEntity(idx)} className="text-spotify-lightgray hover:text-spotify-red">
                    <X size={12} />
                  </button>
                )}
              </span>
            ))}
          </div>
          {canBuild && (
            <div className="flex gap-2">
              <input
                className="spotify-input flex-1 text-sm"
                placeholder="Add entity type (e.g. Protein, Disease)"
                value={newEntity}
                onChange={(e) => setNewEntity(e.target.value)}
                onKeyDown={(e) => e.key === 'Enter' && addEntity()}
              />
              <Button size="sm" variant="secondary" onClick={addEntity} aria-label="Add entity type">
                <Plus size={14} />
              </Button>
            </div>
          )}
        </div>

        <div>
          <label className="text-sm text-spotify-silver font-medium mb-2 inline-flex items-center">
            Relationship Types
            <InfoTooltip text={"Types of connections between entities to extract.\nUse UPPER_SNAKE_CASE naming convention (e.g. WORKS_AT).\nRelationships form edges in the knowledge graph linking entities.\nDefine relationships relevant to your domain for structured querying."} />
          </label>
          <div className="flex flex-wrap gap-2 mb-2">
            {config.ontology.relationship_types.map((rel, idx) => (
              <span
                key={rel}
                className="flex items-center gap-1 bg-spotify-gray px-3 py-1 rounded-full text-xs text-spotify-white"
              >
                {rel}
                {canBuild && (
                  <button aria-label={`Remove ${rel}`} onClick={() => removeRelation(idx)} className="text-spotify-lightgray hover:text-spotify-red">
                    <X size={12} />
                  </button>
                )}
              </span>
            ))}
          </div>
          {canBuild && (
            <div className="flex gap-2">
              <input
                className="spotify-input flex-1 text-sm"
                placeholder="Add relationship type (e.g. INVESTED_IN, CAUSES)"
                value={newRelation}
                onChange={(e) => setNewRelation(e.target.value)}
                onKeyDown={(e) => e.key === 'Enter' && addRelation()}
              />
              <Button size="sm" variant="secondary" onClick={addRelation} aria-label="Add relationship type">
                <Plus size={14} />
              </Button>
            </div>
          )}
        </div>
      </section>}

      {/* LLM */}
      <section>
        <h3 className="text-lg font-semibold text-spotify-white mb-4">Model Configuration</h3>
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
          {isGraph && <Select
            label="Extraction Model"
            tooltip={"The LLM used for entity and relationship extraction.\nLarger models (GPT-4o, Claude) produce higher quality extractions but cost more.\nSmaller models are faster and cheaper for simple documents.\nAlso serves as the default for other stages when not overridden."}
            value={config.extraction_llm_model}
            onChange={(e) => setConfig((prev) => ({ ...prev, extraction_llm_model: e.target.value }))}
            options={
              extractionModels.length > 0
                ? extractionModels.map((c) => ({
                    value: toLitellmId(c),
                    label: `${c.name} (${c.vendor_name})`,
                  }))
                : [{ value: config.extraction_llm_model, label: config.extraction_llm_model }]
            }
          />}
          <Select
            label="Embedding Model"
            tooltip={"Model that converts text into vector representations for similarity search.\nMust match the model used at query time for consistent results.\nHigher-dimension models capture more nuance but use more storage.\nIf not set, falls back to the system embedding model configured in Settings."}
            value={config.embedding_model}
            onChange={(e) => setConfig((prev) => ({ ...prev, embedding_model: e.target.value }))}
            options={
              embeddingModels.length > 0
                ? embeddingModels.map((c) => ({
                    value: toLitellmId(c),
                    label: `${c.name} (${c.vendor_name})`,
                  }))
                : [{ value: config.embedding_model, label: config.embedding_model }]
            }
          />
        </div>
        {llmConfigs.length === 0 && (
          <p className="text-xs text-spotify-lightgray mt-2">
            No LLM configurations found. Add models in the LLM Configurations page.
          </p>
        )}
      </section>

      {/* Evaluation & Synthetic Generation */}
      <section>
        <h3 className="text-lg font-semibold text-spotify-white mb-2">Evaluation &amp; Synthetic Generation</h3>
        <p className="text-xs text-spotify-lightgray mb-4">
          Optional per-stage model overrides. When set to "Use default", the stage
          falls back to the extraction model or the system primary LLM.
        </p>
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
          <Select
            label="Evaluator Model"
            tooltip={"LLM used as the judge for faithfulness, citation scoring, and RAGAS metrics.\nWhen not set, falls back to the system primary LLM.\nUsing a different model than the answer generator reduces self-bias."}
            value={config.evaluator_llm_model || NONE_VALUE}
            onChange={(e) =>
              setConfig((prev) => ({
                ...prev,
                evaluator_llm_model: e.target.value === NONE_VALUE ? null : e.target.value,
              }))
            }
            options={[
              { value: NONE_VALUE, label: '— Use default (system primary) —' },
              ...extractionModels.map((c) => ({
                value: toLitellmId(c),
                label: `${c.name} (${c.vendor_name})`,
              })),
            ]}
          />
          <Select
            label="Synthetic Generation Model"
            tooltip={"LLM used to generate synthetic ground-truth Q&A pairs.\nWhen not set, falls back to the extraction model.\nA creative model can produce more diverse questions."}
            value={config.synthetic_llm_model || NONE_VALUE}
            onChange={(e) =>
              setConfig((prev) => ({
                ...prev,
                synthetic_llm_model: e.target.value === NONE_VALUE ? null : e.target.value,
              }))
            }
            options={[
              { value: NONE_VALUE, label: '— Use default (extraction model) —' },
              ...extractionModels.map((c) => ({
                value: toLitellmId(c),
                label: `${c.name} (${c.vendor_name})`,
              })),
            ]}
          />
        </div>
      </section>

      {/* Retrieval Settings */}
      <section>
        <h3 className="text-lg font-semibold text-spotify-white mb-2">Retrieval Settings</h3>
        <p className="text-xs text-spotify-lightgray mb-4">
          Controls how queries are processed during evaluation and graph execution.
        </p>
        <div className="flex flex-wrap gap-6 mb-4">
          <label className="flex items-center gap-2 text-sm text-spotify-silver cursor-pointer">
            <input
              type="checkbox"
              checked={config.retrieval.use_keyword_search}
              onChange={(e) => updateRetrieval('use_keyword_search', e.target.checked)}
              className="w-4 h-4 accent-spotify-green"
            />
            Keyword Search
            <InfoTooltip text={"Adds BM25 keyword matching alongside vector search.\nCaptures exact term matches that embeddings may miss.\nResults are fused with vector results using RRF.\nRecommended when queries contain specific names or codes."} />
          </label>
          <label className="flex items-center gap-2 text-sm text-spotify-silver cursor-pointer">
            <input
              type="checkbox"
              checked={config.retrieval.use_multi_query}
              onChange={(e) => updateRetrieval('use_multi_query', e.target.checked)}
              className="w-4 h-4 accent-spotify-green"
            />
            Multi-Query Expansion
            <InfoTooltip text={"Generates multiple rephrased versions of the user query.\nEach variant retrieves its own set of results, then all are merged.\nImproves recall by capturing different phrasings of the same intent.\nAdds latency proportional to the number of query variants."} />
          </label>
          <label className="flex items-center gap-2 text-sm text-spotify-silver cursor-pointer">
            <input
              type="checkbox"
              checked={config.retrieval.use_reranking}
              onChange={(e) => updateRetrieval('use_reranking', e.target.checked)}
              className="w-4 h-4 accent-spotify-green"
            />
            Reranking
            <InfoTooltip text={"Applies a cross-encoder model to re-score retrieved chunks.\nMore accurate than vector similarity alone but adds latency.\nRe-orders the top results to push the most relevant ones higher.\nBest used when precision at the top of results matters most."} />
          </label>
        </div>
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
          {config.retrieval.use_multi_query && (
            <>
              <Input
                label="Multi-Query Count"
                tooltip={"Number of query variants to generate (2-10).\nMore variants improve recall but increase LLM calls and latency.\n3-5 is usually a good balance.\nEach variant runs a separate retrieval pass before results are merged."}
                type="number"
                min={2}
                max={10}
                value={config.retrieval.multi_query_count}
                onChange={(e) => updateRetrieval('multi_query_count', Number(e.target.value))}
              />
              <Select
                label="Multi-Query Model"
                tooltip={"LLM used to generate query variants.\nWhen not set, falls back to the extraction model."}
                value={config.retrieval.multi_query_llm_model || NONE_VALUE}
                onChange={(e) =>
                  updateRetrieval('multi_query_llm_model', e.target.value === NONE_VALUE ? null : e.target.value)
                }
                options={[
                  { value: NONE_VALUE, label: '— Use default (extraction model) —' },
                  ...extractionModels.map((c) => ({
                    value: toLitellmId(c),
                    label: `${c.name} (${c.vendor_name})`,
                  })),
                ]}
              />
            </>
          )}
          {config.retrieval.use_reranking && (
            <Select
              label="Reranking Model"
              tooltip={"LLM used to re-score and reorder retrieved chunks.\nWhen not set, falls back to the extraction model."}
              value={config.retrieval.rerank_llm_model || NONE_VALUE}
              onChange={(e) =>
                updateRetrieval('rerank_llm_model', e.target.value === NONE_VALUE ? null : e.target.value)
              }
              options={[
                { value: NONE_VALUE, label: '— Use default (extraction model) —' },
                ...extractionModels.map((c) => ({
                  value: toLitellmId(c),
                  label: `${c.name} (${c.vendor_name})`,
                })),
              ]}
            />
          )}
          <Input
            label="RRF Constant (k)"
            tooltip={"Reciprocal Rank Fusion smoothing constant (1-200).\nControls how much weight is given to lower-ranked results.\nLower k (e.g. 10) heavily favors top-ranked results.\nHigher k (e.g. 60+) gives a more even blend.\nDefault of 60 works well for most retrieval scenarios."}
            type="number"
            min={1}
            max={200}
            value={config.retrieval.rrf_constant}
            onChange={(e) => updateRetrieval('rrf_constant', Number(e.target.value))}
          />
        </div>
      </section>

      {/* Actions */}
      <SaveError text={saveError} />
      {canBuild && (
        <div className="flex gap-3 pt-4 border-t border-spotify-gray">
          <Button onClick={handleSave} disabled={saving}>
            <Save size={16} /> {saving ? 'Saving...' : 'Save Configuration'}
          </Button>
          {store.status === 'processing' ? (
            <Button
              variant="danger"
              onClick={handleCancel}
              disabled={cancelling}
            >
              <Square size={16} /> {cancelling ? 'Stopping...' : 'Stop Extraction'}
            </Button>
          ) : (
            <Button
              variant="secondary"
              onClick={handleExtract}
              disabled={extracting || store.documents.length === 0}
            >
              <Play size={16} /> {extracting ? 'Starting...' : 'Run Extraction'}
            </Button>
          )}
          {store.documents.length === 0 && store.status !== 'processing' && (
            <p className="text-xs text-spotify-lightgray self-center">
              Upload documents first before running extraction.
            </p>
          )}
        </div>
      )}
    </fieldset>
  );
}
