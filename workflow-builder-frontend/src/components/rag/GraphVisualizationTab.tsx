import { useEffect, useState, useRef, useCallback } from 'react';
import type { RAGStoreDetail, GraphSample } from '../../types/rag';
import { useCanBuild } from '../../hooks/useRole';
import * as ragApi from '../../api/rag';
import { useUIStore } from '../../stores/uiStore';
import { useExtractionProgress } from '../../hooks/useExtractionProgress';
import Button from '../shared/Button';
import { RefreshCw, Loader2, Network, Square } from 'lucide-react';

interface Props {
  store: RAGStoreDetail;
  onRefresh?: () => void;
}

const NODE_COLORS: Record<string, string> = {
  Person: '#1DB954',
  Organization: '#F59B23',
  Location: '#4A9EF5',
  Event: '#E22134',
  Concept: '#9B59B6',
  Entity: '#B3B3B3',
};

const DOCUMENT_STAGE_LABELS: Record<string, string> = {
  downloading: 'downloading',
  extracting_text: 'extracting text',
  chunking: 'chunking',
  embedding: 'embedding',
  indexed: 'indexed',
  error: 'error',
};

function formatEta(ms: number): string {
  const totalSeconds = Math.round(ms / 1000);
  if (totalSeconds < 60) return `${totalSeconds}s`;
  const minutes = Math.floor(totalSeconds / 60);
  const seconds = totalSeconds % 60;
  if (minutes < 60) return seconds > 0 ? `${minutes}m ${seconds}s` : `${minutes}m`;
  const hours = Math.floor(minutes / 60);
  const remainMin = minutes % 60;
  return remainMin > 0 ? `${hours}h ${remainMin}m` : `${hours}h`;
}

export default function GraphVisualizationTab({ store, onRefresh }: Props) {
  const [graphData, setGraphData] = useState<GraphSample | null>(null);
  const [loading, setLoading] = useState(false);
  const [cancelling, setCancelling] = useState(false);
  const [ForceGraph, setForceGraph] = useState<any>(null);
  const containerRef = useRef<HTMLDivElement>(null);
  const addToast = useUIStore((s) => s.addToast);
  const canBuild = useCanBuild();

  const handleExtractionComplete = useCallback(() => {
    loadGraphSample();
    onRefresh?.();
  }, [store.id]);

  const progress = useExtractionProgress(store.id, store.status, {
    onComplete: handleExtractionComplete,
  });

  useEffect(() => {
    import('react-force-graph-2d').then((mod) => {
      setForceGraph(() => mod.default);
    }).catch(() => {
      /* fallback to canvas rendering if library not available */
    });
  }, []);

  useEffect(() => {
    loadGraphSample();
  }, [store.id, store.status]);

  const loadGraphSample = async () => {
    setLoading(true);
    try {
      const sample = await ragApi.getGraphSample(store.id);
      setGraphData(sample);
    } catch {
      setGraphData({ nodes: [], links: [] });
    } finally {
      setLoading(false);
    }
  };

  const handleCancelExtraction = async () => {
    setCancelling(true);
    try {
      await ragApi.cancelExtraction(store.id);
      addToast('Extraction stopped', 'success');
      onRefresh?.();
      loadGraphSample();
    } catch (err) {
      addToast((err as Error).message, 'error');
    } finally {
      setCancelling(false);
    }
  };

  const isProcessing = store.status === 'processing';

  const progressPercent = (() => {
    if (!isProcessing) return 0;
    if (progress.phase === 'graph_building' && progress.graphProgress) {
      return progress.graphProgress.percent;
    }
    if (progress.phase === 'documents' && progress.documentProgress) {
      const { index, total } = progress.documentProgress;
      return total > 0 ? Math.round((index / total) * 100) : 0;
    }
    return 0;
  })();

  const liveTripleCount =
    progress.graphProgress?.tripleCount ?? store.triple_count;

  const nodeCanvasObject = useCallback((node: any, ctx: CanvasRenderingContext2D, globalScale: number) => {
    const label = node.label || node.id;
    const fontSize = 12 / globalScale;
    const nodeColor = NODE_COLORS[node.type] || NODE_COLORS.Entity;

    ctx.beginPath();
    ctx.arc(node.x, node.y, 5, 0, 2 * Math.PI);
    ctx.fillStyle = nodeColor;
    ctx.fill();

    ctx.font = `${fontSize}px Sans-Serif`;
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.fillStyle = '#FFFFFF';
    ctx.fillText(label.slice(0, 25), node.x, node.y + 10);
  }, []);

  const linkCanvasObject = useCallback((link: any, ctx: CanvasRenderingContext2D, globalScale: number) => {
    const start = link.source;
    const end = link.target;
    if (!start || !end || typeof start.x !== 'number') return;

    ctx.beginPath();
    ctx.moveTo(start.x, start.y);
    ctx.lineTo(end.x, end.y);
    ctx.strokeStyle = '#535353';
    ctx.lineWidth = 0.5;
    ctx.stroke();

    if (link.label) {
      const midX = (start.x + end.x) / 2;
      const midY = (start.y + end.y) / 2;
      const fontSize = 9 / globalScale;
      ctx.font = `${fontSize}px Sans-Serif`;
      ctx.textAlign = 'center';
      ctx.fillStyle = '#535353';
      ctx.fillText(link.label, midX, midY - 3);
    }
  }, []);

  const [graphSize, setGraphSize] = useState(800);

  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;
    const observer = new ResizeObserver((entries) => {
      const w = entries[0]?.contentRect.width;
      if (w && w > 0) setGraphSize(Math.round(w));
    });
    observer.observe(el);
    return () => observer.disconnect();
  }, []);

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-4">
          <div className="text-sm text-spotify-silver">
            <span className="text-spotify-white font-medium">{liveTripleCount}</span> triples
          </div>
          <div className="text-sm text-spotify-silver">
            <span className="text-spotify-white font-medium">{store.document_count}</span> documents
          </div>
          {isProcessing && <ExtractionStatusLine progress={progress} />}
        </div>
        <div className="flex items-center gap-2">
          {isProcessing && canBuild && (
            <Button size="sm" variant="danger" onClick={handleCancelExtraction} disabled={cancelling}>
              <Square size={14} /> {cancelling ? 'Stopping...' : 'Stop'}
            </Button>
          )}
          <Button size="sm" variant="secondary" onClick={loadGraphSample} disabled={loading}>
            <RefreshCw size={14} className={loading ? 'animate-spin' : ''} /> Refresh
          </Button>
        </div>
      </div>

      {isProcessing && (
        <div className="space-y-1">
          <div className="w-full bg-spotify-gray rounded-full h-2">
            <div
              className={`h-2 rounded-full transition-all duration-500 ${
                progressPercent > 0 ? 'bg-spotify-green' : 'bg-spotify-green animate-pulse'
              }`}
              style={{ width: progressPercent > 0 ? `${progressPercent}%` : '5%' }}
            />
          </div>
          <div className="flex justify-between text-xs text-spotify-lightgray">
            <span>
              {progress.phase === 'graph_building'
                ? 'Building graph'
                : progress.phase === 'documents'
                  ? 'Processing documents'
                  : 'Starting...'}
            </span>
            {progressPercent > 0 && <span>{progressPercent.toFixed(1)}%</span>}
          </div>
        </div>
      )}

      <div
        ref={containerRef}
        className="bg-spotify-darkgray border border-spotify-gray rounded-xl overflow-hidden"
        style={{ height: graphSize }}
      >
        {loading ? (
          <div className="flex items-center justify-center h-full">
            <Loader2 className="animate-spin text-spotify-green" size={32} />
          </div>
        ) : graphData && graphData.nodes.length > 0 && ForceGraph ? (
          <ForceGraph
            graphData={graphData}
            width={graphSize}
            height={graphSize}
            backgroundColor="#121212"
            nodeCanvasObject={nodeCanvasObject}
            linkCanvasObject={linkCanvasObject}
            nodeRelSize={5}
            linkDirectionalArrowLength={3}
            linkDirectionalArrowRelPos={1}
            cooldownTicks={100}
            enableZoomInteraction={true}
            enablePanInteraction={true}
          />
        ) : graphData && graphData.nodes.length > 0 ? (
          <FallbackCanvas data={graphData} width={graphSize} height={graphSize} />
        ) : (
          <div className="flex flex-col items-center justify-center h-full text-center">
            <Network size={48} className="text-spotify-lightgray mb-3" />
            <p className="text-spotify-silver text-sm">
              {store.status === 'draft' && canBuild
                ? 'Run extraction to generate the knowledge graph.'
                : store.status === 'processing'
                  ? 'Graph extraction is in progress...'
                  : 'No graph data available.'}
            </p>
          </div>
        )}
      </div>

      {graphData && graphData.nodes.length > 0 && (
        <div className="flex flex-wrap gap-3">
          {Object.entries(NODE_COLORS).map(([type, color]) => {
            const count = graphData.nodes.filter((n) => n.type === type).length;
            if (count === 0) return null;
            return (
              <div key={type} className="flex items-center gap-1.5 text-xs text-spotify-silver">
                <span className="w-3 h-3 rounded-full" style={{ backgroundColor: color }} />
                {type} ({count})
              </div>
            );
          })}
        </div>
      )}

      {store.neo4j_database && (
        <div className="bg-spotify-gray/30 rounded-lg p-4">
          <h4 className="text-sm font-medium text-spotify-white mb-2">Database Details</h4>
          <div className="grid grid-cols-2 gap-2 text-sm">
            <div className="text-spotify-lightgray">Neo4j Database:</div>
            <div className="text-spotify-silver font-mono">{store.neo4j_database}</div>
            <div className="text-spotify-lightgray">Status:</div>
            <div className={`capitalize ${
              store.status === 'ready' ? 'text-spotify-green' :
              store.status === 'error' ? 'text-spotify-red' :
              'text-spotify-silver'
            }`}>{store.status}</div>
          </div>
          {store.error_message && (
            <p className="mt-2 text-xs text-spotify-red">{store.error_message}</p>
          )}
        </div>
      )}
    </div>
  );
}

function ExtractionStatusLine({
  progress,
}: {
  progress: ReturnType<typeof useExtractionProgress>;
}) {
  const { phase, documentProgress, graphProgress } = progress;

  let text: string;
  if (phase === 'graph_building' && graphProgress) {
    const etaPart = graphProgress.etaMs > 0 ? ` | ETA ~${formatEta(graphProgress.etaMs)}` : '';
    text = `Building graph \u2014 batch ${graphProgress.batchIndex}/${graphProgress.batchTotal} | ${graphProgress.tripleCount} triples${etaPart}`;
  } else if (phase === 'documents' && documentProgress) {
    const stageName = DOCUMENT_STAGE_LABELS[documentProgress.stage] ?? documentProgress.stage;
    const etaPart =
      documentProgress.etaRemainingMs && documentProgress.etaRemainingMs > 0
        ? ` | ETA ~${formatEta(documentProgress.etaRemainingMs)}`
        : '';
    text = `Document ${documentProgress.index}/${documentProgress.total}: ${documentProgress.name} (${stageName})${etaPart}`;
  } else {
    text = 'Extracting...';
  }

  return (
    <div className="flex items-center gap-2 text-spotify-yellow text-sm">
      <Loader2 size={14} className="animate-spin" />
      <span className="truncate max-w-md">{text}</span>
    </div>
  );
}

function FallbackCanvas({ data, width, height }: { data: GraphSample; width: number; height: number }) {
  const canvasRef = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    const dpr = window.devicePixelRatio;
    canvas.width = width * dpr;
    canvas.height = height * dpr;
    ctx.scale(dpr, dpr);

    ctx.fillStyle = '#121212';
    ctx.fillRect(0, 0, width, height);

    const positions: Record<string, { x: number; y: number }> = {};
    const cx = width / 2;
    const cy = height / 2;
    const radius = Math.min(width, height) * 0.35;

    data.nodes.forEach((node, i) => {
      const angle = (2 * Math.PI * i) / data.nodes.length;
      positions[node.id] = { x: cx + radius * Math.cos(angle), y: cy + radius * Math.sin(angle) };
    });

    ctx.lineWidth = 0.5;
    ctx.strokeStyle = '#535353';
    for (const link of data.links) {
      const src = positions[link.source];
      const tgt = positions[link.target];
      if (!src || !tgt) continue;
      ctx.beginPath();
      ctx.moveTo(src.x, src.y);
      ctx.lineTo(tgt.x, tgt.y);
      ctx.stroke();
    }

    for (const node of data.nodes) {
      const pos = positions[node.id];
      if (!pos) continue;
      ctx.beginPath();
      ctx.arc(pos.x, pos.y, 6, 0, 2 * Math.PI);
      ctx.fillStyle = NODE_COLORS[node.type] || NODE_COLORS.Entity;
      ctx.fill();
      ctx.fillStyle = '#FFFFFF';
      ctx.font = '10px sans-serif';
      ctx.textAlign = 'center';
      ctx.fillText(node.label.slice(0, 20), pos.x, pos.y + 16);
    }
  }, [data, width, height]);

  return <canvas ref={canvasRef} style={{ width: '100%', height: '100%' }} />;
}
