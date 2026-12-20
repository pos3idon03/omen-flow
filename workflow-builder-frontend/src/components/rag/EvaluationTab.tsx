import { useEffect, useState, useCallback } from 'react';
import type {
  RAGStoreDetail,
  EvaluationResult,
  EvaluationResultItem,
  EvaluationRun,
  GroundTruthQuestion,
  RegressionAlert,
  SyntheticGenRequest,
} from '../../types/rag';
import { useUIStore } from '../../stores/uiStore';
import { useCanBuild } from '../../hooks/useRole';
import * as ragApi from '../../api/rag';
import Button from '../shared/Button';
import NeedsBuilderRole from '../shared/NeedsBuilderRole';
import {
  Play,
  Plus,
  Trash2,
  Loader2,
  Sparkles,
  ChevronDown,
  ChevronUp,
  Star,
  AlertTriangle,
  Check,
  X,
  History,
  BookOpen,
} from 'lucide-react';

interface Props {
  store: RAGStoreDetail;
}

type SubTab = 'evaluate' | 'history';
type GTFilter = 'all' | 'human' | 'synthetic';
type StatusTier = 'success' | 'warning' | 'error' | 'neutral';

export function isErrorAnswer(answer: string): boolean {
  return /^Error\b|Exception|Traceback/i.test(answer);
}

export function faithfulnessStatus(value: number): StatusTier {
  if (value >= 0.7) return 'success';
  if (value >= 0.3) return 'neutral';
  return 'error';
}

export function latencyStatus(seconds: number): StatusTier {
  if (seconds <= 2) return 'success';
  if (seconds <= 10) return 'neutral';
  return 'warning';
}

const STATUS_STYLES: Record<StatusTier, { bg: string; text: string }> = {
  success: { bg: 'bg-eval-success-bg', text: 'text-eval-success-text' },
  warning: { bg: 'bg-orange-50', text: 'text-eval-warn' },
  error: { bg: 'bg-eval-error-bg', text: 'text-eval-error-text' },
  neutral: { bg: 'bg-spotify-gray/30', text: 'text-spotify-white' },
};

export default function EvaluationTab({ store }: Props) {
  const addToast = useUIStore((s) => s.addToast);
  const canBuild = useCanBuild();

  const [subTab, setSubTab] = useState<SubTab>('evaluate');
  const [questions, setQuestions] = useState<GroundTruthQuestion[]>([]);
  const [gtFilter, setGtFilter] = useState<GTFilter>('all');
  const [newQuestion, setNewQuestion] = useState('');
  const [newAnswer, setNewAnswer] = useState('');
  const [saving, setSaving] = useState(false);
  const [deletingId, setDeletingId] = useState<string | null>(null);

  const [result, setResult] = useState<EvaluationResult | null>(null);
  const [running, setRunning] = useState(false);
  const [loading, setLoading] = useState(true);

  const [generating, setGenerating] = useState(false);
  const [synCount, setSynCount] = useState(10);

  const [history, setHistory] = useState<EvaluationRun[]>([]);
  const [loadingHistory, setLoadingHistory] = useState(false);

  const loadData = useCallback(async () => {
    setLoading(true);
    try {
      const [gt, latest] = await Promise.all([
        ragApi.listGroundTruth(store.id),
        ragApi.getLatestEvaluation(store.id),
      ]);
      setQuestions(gt);
      if (latest) setResult(latest);
    } catch {
      addToast('Failed to load evaluation data', 'error');
    } finally {
      setLoading(false);
    }
  }, [store.id, addToast]);

  useEffect(() => {
    loadData();
  }, [loadData]);

  const loadHistory = useCallback(async () => {
    setLoadingHistory(true);
    try {
      const runs = await ragApi.listEvaluationHistory(store.id);
      setHistory(runs);
    } catch {
      addToast('Failed to load history', 'error');
    } finally {
      setLoadingHistory(false);
    }
  }, [store.id, addToast]);

  useEffect(() => {
    if (subTab === 'history') loadHistory();
  }, [subTab, loadHistory]);

  const handleAdd = async () => {
    if (!newQuestion.trim() || !newAnswer.trim()) {
      addToast('Both question and expected answer are required', 'error');
      return;
    }
    setSaving(true);
    try {
      const created = await ragApi.addGroundTruth(store.id, newQuestion.trim(), newAnswer.trim());
      setQuestions((prev) => [...prev, created]);
      setNewQuestion('');
      setNewAnswer('');
    } catch (err) {
      addToast((err as Error).message, 'error');
    } finally {
      setSaving(false);
    }
  };

  const handleDelete = async (questionId: string) => {
    setDeletingId(questionId);
    try {
      await ragApi.deleteGroundTruth(store.id, questionId);
      setQuestions((prev) => prev.filter((q) => q.id !== questionId));
    } catch (err) {
      addToast((err as Error).message, 'error');
    } finally {
      setDeletingId(null);
    }
  };

  const handleApproveReject = async (questionId: string, status: 'approved' | 'rejected') => {
    try {
      const updated = await ragApi.updateGroundTruth(store.id, questionId, { status });
      setQuestions((prev) => prev.map((q) => (q.id === questionId ? updated : q)));
    } catch (err) {
      addToast((err as Error).message, 'error');
    }
  };

  const handleFieldChange = (questionId: string, field: 'question' | 'expected_answer', value: string) => {
    setQuestions((prev) =>
      prev.map((q) => (q.id === questionId ? { ...q, [field]: value } : q)),
    );
  };

  const handleFieldBlur = async (questionId: string, field: 'question' | 'expected_answer') => {
    const q = questions.find((item) => item.id === questionId);
    if (!q || !canBuild) return;
    try {
      await ragApi.updateGroundTruth(store.id, questionId, { [field]: q[field] });
    } catch (err) {
      addToast((err as Error).message, 'error');
    }
  };

  const handleRun = async () => {
    const approved = questions.filter((q) => q.status === 'approved');
    if (approved.length === 0) {
      addToast('Add at least one approved question', 'error');
      return;
    }
    setRunning(true);
    try {
      const pairs = approved.map((q) => ({
        question: q.question,
        expected_answer: q.expected_answer,
        relevant_chunk_ids: q.relevant_chunk_ids,
      }));
      const res = await ragApi.evaluateRAG(store.id, pairs);
      setResult(res);
      addToast('Evaluation complete', 'success');
    } catch (err) {
      addToast((err as Error).message, 'error');
    } finally {
      setRunning(false);
    }
  };

  const handleGenerate = async () => {
    setGenerating(true);
    try {
      const req: SyntheticGenRequest = {
        count: synCount,
        difficulty_mix: {
          single_fact: 0.4,
          multi_hop: 0.3,
          unanswerable: 0.1,
          ambiguous: 0.2,
        },
        auto_approve: false,
      };
      const res = await ragApi.generateSyntheticGroundTruth(store.id, req);
      addToast(`Generated ${res.accepted} questions (${res.rejected} rejected)`, 'success');
      setQuestions((prev) => [...prev, ...res.items]);
    } catch (err) {
      addToast((err as Error).message, 'error');
    } finally {
      setGenerating(false);
    }
  };

  const handleSetBaseline = async (runId: string) => {
    try {
      await ragApi.setEvaluationBaseline(store.id, runId);
      setHistory((prev) =>
        prev.map((r) => ({ ...r, is_baseline: r.id === runId })),
      );
      addToast('Baseline set', 'success');
    } catch (err) {
      addToast((err as Error).message, 'error');
    }
  };

  const filteredQuestions = questions.filter((q) => {
    if (gtFilter === 'human') return !q.is_synthetic;
    if (gtFilter === 'synthetic') return q.is_synthetic;
    return true;
  });

  if (loading) {
    return (
      <div className="flex items-center justify-center py-12 text-spotify-silver">
        <Loader2 size={20} className="animate-spin mr-2" /> Loading evaluation data...
      </div>
    );
  }

  return (
    <div className="space-y-8">
      {/* Sub-tab toggle */}
      <div className="flex gap-2">
        <Button
          size="sm"
          variant={subTab === 'history' ? 'primary' : 'ghost'}
          onClick={() => setSubTab(subTab === 'history' ? 'evaluate' : 'history')}
        >
          <History size={14} /> History
        </Button>
      </div>

      {subTab === 'evaluate' && (
        <>
          {/* Regression alerts */}
          {result?.regression_alerts && result.regression_alerts.length > 0 && (
            <RegressionBanner alerts={result.regression_alerts} />
          )}

          {/* Ground Truth Questions */}
          <section>
            <div className="flex items-center justify-between mb-2">
              <h3 className="text-lg font-semibold text-spotify-white">Ground Truth Questions</h3>
              <div className="flex gap-2 items-center">
                <select
                  className="spotify-input text-xs py-1 px-2"
                  value={gtFilter}
                  onChange={(e) => setGtFilter(e.target.value as GTFilter)}
                >
                  <option value="all">All</option>
                  <option value="human">Human</option>
                  <option value="synthetic">Synthetic</option>
                </select>
                {canBuild && (
                  <div className="flex items-center gap-1">
                    <input
                      type="number"
                      className="spotify-input text-xs py-1 px-2 w-16"
                      min={1}
                      max={100}
                      value={synCount}
                      onChange={(e) => setSynCount(Number(e.target.value))}
                    />
                    <Button
                      size="sm"
                      variant="secondary"
                      onClick={handleGenerate}
                      disabled={generating || store.status !== 'ready'}
                    >
                      {generating ? (
                        <Loader2 size={14} className="animate-spin" />
                      ) : (
                        <Sparkles size={14} />
                      )}
                      Generate
                    </Button>
                  </div>
                )}
              </div>
            </div>

            {canBuild ? (
              <p className="text-sm text-spotify-silver mb-4">
                Add golden questions with expected answers, or generate synthetic ones from your indexed data.
              </p>
            ) : (
              <div className="mb-4"><NeedsBuilderRole /></div>
            )}
            {!canBuild && questions.length === 0 && <p className="text-sm text-spotify-silver">No questions yet.</p>}

            <div className="space-y-3">
              {filteredQuestions.map((q) => (
                <div key={q.id} className="grid grid-cols-[1fr_1fr_auto] gap-3 items-start">
                  <div className="flex items-start gap-2">
                    <textarea
                      className="spotify-input text-sm flex-1 resize-none overflow-y-auto"
                      rows={3}
                      value={q.question}
                      onChange={(e) => handleFieldChange(q.id, 'question', e.target.value)}
                      onBlur={() => handleFieldBlur(q.id, 'question')}
                      readOnly={!canBuild}
                      aria-label="Question"
                    />
                    <div className="flex flex-col gap-1 pt-1">
                      {q.is_synthetic && (
                        <span className="text-[10px] bg-purple-600/30 text-black px-1.5 py-0.5 rounded whitespace-nowrap">
                          synthetic
                        </span>
                      )}
                      {q.status === 'pending' && (
                        <span className="text-[10px] bg-yellow-600/30 text-black px-1.5 py-0.5 rounded whitespace-nowrap">
                          pending
                        </span>
                      )}
                    </div>
                  </div>
                  <textarea
                    className="spotify-input text-sm resize-none overflow-y-auto"
                    rows={3}
                    value={q.expected_answer}
                    onChange={(e) => handleFieldChange(q.id, 'expected_answer', e.target.value)}
                    onBlur={() => handleFieldBlur(q.id, 'expected_answer')}
                    readOnly={!canBuild}
                    aria-label="Expected answer"
                  />
                  {canBuild && (
                    <div className="flex gap-1">
                      {q.status === 'pending' && (
                        <>
                          <Button size="sm" variant="ghost" aria-label="Approve question" onClick={() => handleApproveReject(q.id, 'approved')}>
                            <Check size={12} />
                          </Button>
                          <Button size="sm" variant="ghost" aria-label="Reject question" onClick={() => handleApproveReject(q.id, 'rejected')}>
                            <X size={12} />
                          </Button>
                        </>
                      )}
                      <Button
                        size="sm"
                        variant="ghost"
                        aria-label="Delete question"
                        onClick={() => handleDelete(q.id)}
                        disabled={deletingId === q.id}
                      >
                        {deletingId === q.id ? (
                          <Loader2 size={12} className="animate-spin" />
                        ) : (
                          <Trash2 size={12} />
                        )}
                      </Button>
                    </div>
                  )}
                </div>
              ))}
            </div>

            {canBuild && (
              <div className="grid grid-cols-[1fr_1fr_auto] gap-3 items-start mt-3">
                <textarea
                  className="spotify-input text-sm resize-none overflow-y-auto"
                  rows={3}
                  placeholder="Question"
                  value={newQuestion}
                  onChange={(e) => setNewQuestion(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter' && !e.shiftKey) {
                      e.preventDefault();
                      handleAdd();
                    }
                  }}
                />
                <textarea
                  className="spotify-input text-sm resize-none overflow-y-auto"
                  rows={3}
                  placeholder="Expected answer"
                  value={newAnswer}
                  onChange={(e) => setNewAnswer(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter' && !e.shiftKey) {
                      e.preventDefault();
                      handleAdd();
                    }
                  }}
                />
                <Button size="sm" variant="secondary" aria-label="Add question" onClick={handleAdd} disabled={saving}>
                  {saving ? <Loader2 size={14} className="animate-spin" /> : <Plus size={14} />}
                </Button>
              </div>
            )}

            {canBuild && (
              <div className="mt-4">
                <Button
                  onClick={handleRun}
                  disabled={running || store.status !== 'ready' || questions.filter((q) => q.status === 'approved').length === 0}
                >
                  {running ? (
                    <><Loader2 size={16} className="animate-spin" /> Running...</>
                  ) : (
                    <><Play size={16} /> Run Evaluation</>
                  )}
                </Button>
              </div>
            )}
          </section>

          {/* Results */}
          {result && (
            <>
              <section>
                <h3 className="text-lg font-semibold text-spotify-white mb-4">Summary</h3>
                <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
                  <SummaryCard
                    label="GraphRAG Faithfulness"
                    value={`${(result.summary.avg_graph_faithfulness * 100).toFixed(1)}%`}
                    status={faithfulnessStatus(result.summary.avg_graph_faithfulness)}
                  />
                  <SummaryCard
                    label="Vector RAG Faithfulness"
                    value={`${(result.summary.avg_vector_faithfulness * 100).toFixed(1)}%`}
                    status={faithfulnessStatus(result.summary.avg_vector_faithfulness)}
                  />
                  <SummaryCard
                    label="GraphRAG Latency"
                    value={`${result.summary.total_graph_latency_s.toFixed(1)}s`}
                    status={latencyStatus(result.summary.total_graph_latency_s)}
                  />
                  <SummaryCard
                    label="Vector RAG Latency"
                    value={`${result.summary.total_vector_latency_s.toFixed(1)}s`}
                    status={latencyStatus(result.summary.total_vector_latency_s)}
                  />
                </div>

                {result.summary.avg_graph_recall !== undefined && (
                  <div className="grid grid-cols-2 md:grid-cols-3 gap-4 mt-4">
                    <SummaryCard label="Graph Recall@k" value={`${((result.summary.avg_graph_recall ?? 0) * 100).toFixed(1)}%`} status={faithfulnessStatus(result.summary.avg_graph_recall ?? 0)} />
                    <SummaryCard label="Graph MRR" value={(result.summary.avg_graph_mrr ?? 0).toFixed(3)} status="neutral" />
                    <SummaryCard label="Graph nDCG" value={(result.summary.avg_graph_ndcg ?? 0).toFixed(3)} status="neutral" />
                    <SummaryCard label="Vector Recall@k" value={`${((result.summary.avg_vector_recall ?? 0) * 100).toFixed(1)}%`} status={faithfulnessStatus(result.summary.avg_vector_recall ?? 0)} />
                    <SummaryCard label="Vector MRR" value={(result.summary.avg_vector_mrr ?? 0).toFixed(3)} status="neutral" />
                    <SummaryCard label="Vector nDCG" value={(result.summary.avg_vector_ndcg ?? 0).toFixed(3)} status="neutral" />
                  </div>
                )}
              </section>

              <section>
                <h3 className="text-lg font-semibold text-spotify-white mb-4">Head-to-Head Comparison</h3>
                <div className="space-y-4">
                  {result.results.map((item, idx) => (
                    <ComparisonCard key={idx} item={item} index={idx} />
                  ))}
                </div>
              </section>
            </>
          )}
        </>
      )}

      {subTab === 'history' && (
        <section>
          <h3 className="text-lg font-semibold text-spotify-white mb-4">Evaluation History</h3>
          {loadingHistory ? (
            <div className="flex items-center text-spotify-silver py-8">
              <Loader2 size={16} className="animate-spin mr-2" /> Loading...
            </div>
          ) : history.length === 0 ? (
            <p className="text-spotify-silver text-sm">No evaluation runs yet.</p>
          ) : (
            <div className="space-y-2">
              {history.map((run) => (
                <div
                  key={run.id}
                  className="flex items-center justify-between bg-spotify-gray/20 rounded-lg border border-spotify-gray p-3"
                >
                  <div className="flex items-center gap-3">
                    {run.is_baseline && (
                      <Star size={14} className="text-yellow-400 fill-yellow-400" />
                    )}
                    <div>
                      <p className="text-sm text-spotify-white">
                        {run.run_label || run.created_at || run.id.slice(0, 8)}
                      </p>
                      <p className="text-xs text-spotify-lightgray font-mono tabular-nums">
                        Faith: {((run.summary?.avg_graph_faithfulness ?? 0) * 100).toFixed(0)}% graph
                        {' / '}
                        {((run.summary?.avg_vector_faithfulness ?? 0) * 100).toFixed(0)}% vector
                        {run.summary?.avg_graph_recall !== undefined && (
                          <> &middot; Recall: {((run.summary.avg_graph_recall ?? 0) * 100).toFixed(0)}%</>
                        )}
                      </p>
                    </div>
                  </div>
                  <div className="flex gap-2">
                    {canBuild && !run.is_baseline && (
                      <Button size="sm" variant="ghost" onClick={() => handleSetBaseline(run.id)}>
                        <Star size={12} /> Baseline
                      </Button>
                    )}
                  </div>
                </div>
              ))}
            </div>
          )}
        </section>
      )}
    </div>
  );
}

function RegressionBanner({ alerts }: { alerts: RegressionAlert[] }) {
  return (
    <div className="bg-red-900/30 border border-red-700 rounded-lg p-4">
      <div className="flex items-center gap-2 mb-2">
        <AlertTriangle size={16} className="text-red-400" />
        <span className="text-sm font-medium text-red-300">
          Regression detected in {alerts.length} metric{alerts.length > 1 ? 's' : ''}
        </span>
      </div>
      <div className="space-y-1">
        {alerts.map((a) => (
          <p key={a.metric} className="text-xs text-red-200">
            <span className="font-medium">{a.metric}</span>: {a.baseline_value.toFixed(3)} &rarr; {a.current_value.toFixed(3)}{' '}
            <span className="text-red-400">({a.delta > 0 ? '+' : ''}{a.delta.toFixed(3)})</span>
          </p>
        ))}
      </div>
    </div>
  );
}

export function SummaryCard({ label, value, status = 'neutral' }: { label: string; value: string; status?: StatusTier }) {
  const styles = STATUS_STYLES[status];
  return (
    <div className={`${styles.bg} rounded-lg p-4 border ${status === 'error' ? 'border-red-200' : status === 'success' ? 'border-green-200' : status === 'warning' ? 'border-orange-200' : 'border-transparent'}`}>
      <p className="text-xs text-spotify-lightgray mb-1">{label}</p>
      <p className={`text-xl font-bold font-mono tabular-nums ${styles.text}`}>
        {value}
      </p>
    </div>
  );
}

export function ComparisonCard({ item, index }: { item: EvaluationResultItem; index: number }) {
  const [expanded, setExpanded] = useState(false);

  return (
    <div className="rounded-lg border border-spotify-gray overflow-hidden">
      {/* Question Header Zone */}
      <div className="flex items-center justify-between bg-eval-zone px-4 py-3 border-b border-spotify-gray">
        <p className="text-sm font-semibold text-spotify-white">
          Q{index + 1}: {item.question}
        </p>
        <button
          className="text-spotify-silver hover:text-spotify-white transition-colors"
          onClick={() => setExpanded((v) => !v)}
        >
          {expanded ? <ChevronUp size={16} /> : <ChevronDown size={16} />}
        </button>
      </div>

      <div className="p-4 space-y-4">
        {/* Ground Truth Reference Box */}
        {item.expected_answer && (
          <div className="bg-eval-ground border border-slate-200 rounded-md p-3 flex items-start gap-2">
            <BookOpen size={14} className="text-spotify-lightgray mt-0.5 shrink-0" />
            <div>
              <span className="text-[10px] font-medium uppercase tracking-wider text-spotify-lightgray">Reference Answer</span>
              <p className="text-sm text-spotify-silver mt-0.5">{item.expected_answer}</p>
            </div>
          </div>
        )}

        {/* Model Columns with Distinct Tints */}
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-0">
          <div className="bg-eval-graph-tint rounded-t-lg sm:rounded-tr-none sm:rounded-l-lg p-3 border-b sm:border-b-0 sm:border-r border-slate-200">
            <PipelineResult label="GraphRAG" data={item.graph_rag} highlight />
          </div>
          <div className="bg-eval-vector-tint rounded-b-lg sm:rounded-bl-none sm:rounded-r-lg p-3">
            <PipelineResult label="Vector RAG" data={item.vector_rag} />
          </div>
        </div>

        {expanded && (
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 pt-2 border-t border-spotify-gray">
            <ChunkList label="GraphRAG Chunks" chunks={item.graph_rag.retrieved_chunks} />
            <ChunkList label="Vector RAG Chunks" chunks={item.vector_rag.retrieved_chunks} />
          </div>
        )}
      </div>
    </div>
  );
}

function MetricBadge({ label, value, status = 'neutral' }: { label: string; value: string; status?: StatusTier }) {
  const styles = STATUS_STYLES[status];
  return (
    <span className={`inline-flex items-center gap-1 px-1.5 py-0.5 rounded text-[10px] font-medium font-mono tabular-nums ${styles.bg} ${styles.text} ${status !== 'neutral' ? 'border' : ''} ${status === 'error' ? 'border-red-200' : status === 'success' ? 'border-green-200' : status === 'warning' ? 'border-orange-200' : ''}`}>
      {label}: {value}
    </span>
  );
}

export function PipelineResult({
  label,
  data,
  highlight,
}: {
  label: string;
  data: EvaluationResultItem['graph_rag'];
  highlight?: boolean;
}) {
  const metrics = data.retrieval_metrics;
  const hasError = isErrorAnswer(data.answer);
  const fStatus = faithfulnessStatus(data.faithfulness);
  const lStatus = latencyStatus(data.latency_s);

  return (
    <div>
      <div className="flex items-center justify-between mb-2">
        <span className={`text-xs font-semibold flex items-center gap-1 ${highlight ? 'text-spotify-green' : 'text-spotify-silver'}`}>
          {hasError && <AlertTriangle size={12} className="text-eval-error-text" />}
          {label}
        </span>
      </div>

      {/* Metric Badges */}
      <div className="flex flex-wrap gap-1.5 mb-2">
        <MetricBadge label="Faith" value={`${(data.faithfulness * 100).toFixed(0)}%`} status={fStatus} />
        <MetricBadge label="Time" value={`${data.latency_s}s`} status={lStatus} />
        <MetricBadge label="Tokens" value={`${data.tokens}`} />
      </div>

      {metrics && (
        <div className="flex gap-2 mb-2">
          <span className="text-[10px] font-mono tabular-nums text-spotify-lightgray">R@k: {(metrics.recall_at_k * 100).toFixed(0)}%</span>
          <span className="text-[10px] font-mono tabular-nums text-spotify-lightgray">MRR: {metrics.mrr.toFixed(2)}</span>
          <span className="text-[10px] font-mono tabular-nums text-spotify-lightgray">nDCG: {metrics.ndcg_at_k.toFixed(2)}</span>
        </div>
      )}
      {data.citation_precision !== undefined && (
        <div className="flex gap-2 mb-2">
          <span className="text-[10px] font-mono tabular-nums text-spotify-lightgray">Cite Prec: {(data.citation_precision * 100).toFixed(0)}%</span>
          <span className="text-[10px] font-mono tabular-nums text-spotify-lightgray">Cite Rec: {((data.citation_recall ?? 0) * 100).toFixed(0)}%</span>
        </div>
      )}

      {hasError ? (
        <pre className="bg-gray-900 border border-red-300 rounded p-3 overflow-x-auto">
          <code className="text-xs text-[#FCA5A5] font-mono whitespace-pre-wrap break-words">{data.answer}</code>
        </pre>
      ) : (
        <p className={`text-sm text-spotify-silver rounded p-3 ${fStatus === 'success' ? 'bg-eval-success-bg' : 'bg-spotify-black/30'}`}>
          {data.answer}
        </p>
      )}
    </div>
  );
}

function ChunkList({
  label,
  chunks,
}: {
  label: string;
  chunks?: { id: string; chunk_text_preview: string; rank: number; rrf_score?: number | null }[];
}) {
  if (!chunks || chunks.length === 0) return null;
  return (
    <div>
      <p className="text-xs font-medium text-spotify-lightgray mb-2">{label}</p>
      <div className="space-y-1.5 max-h-48 overflow-y-auto">
        {chunks.map((c) => (
          <div key={`${c.id}-${c.rank}`} className="text-[11px] bg-spotify-black/20 rounded p-2">
            <span className="text-spotify-silver font-medium font-mono tabular-nums">#{c.rank}</span>
            {c.rrf_score != null && (
              <span className="text-spotify-lightgray ml-2 font-mono tabular-nums">rrf: {c.rrf_score.toFixed(4)}</span>
            )}
            <p className="text-spotify-lightgray mt-0.5 line-clamp-2">{c.chunk_text_preview}</p>
          </div>
        ))}
      </div>
    </div>
  );
}
