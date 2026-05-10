import { useEffect, useMemo, useState, useRef } from 'react';
import { useParams, useNavigate } from 'react-router-dom';
import { useRAGStore } from '../stores/ragStore';
import { useUIStore } from '../stores/uiStore';
import TopBar from '../components/layout/TopBar';
import Button from '../components/shared/Button';
import DataIngestionTab from '../components/rag/DataIngestionTab';
import ExtractionConfigTab from '../components/rag/ExtractionConfigTab';
import GraphVisualizationTab from '../components/rag/GraphVisualizationTab';
import EvaluationTab from '../components/rag/EvaluationTab';
import QueryPlaygroundTab from '../components/rag/QueryPlaygroundTab';
import { ArrowLeft, Loader2 } from 'lucide-react';
import * as ragApi from '../api/rag';

type TabId = 'ingest' | 'extraction' | 'graph' | 'evaluation' | 'playground';

const ALL_TABS: { id: TabId; label: string; graphOnly?: boolean }[] = [
  { id: 'ingest', label: 'Data Ingestion' },
  { id: 'extraction', label: 'Extraction & Chunking' },
  { id: 'graph', label: 'Graph Visualization', graphOnly: true },
  { id: 'evaluation', label: 'Evaluation & QA' },
  { id: 'playground', label: 'Query Playground' },
];

export default function RAGDetailPage() {
  const { id } = useParams<{ id: string }>();
  const navigate = useNavigate();
  const currentStore = useRAGStore((s) => s.currentStore);
  const loading = useRAGStore((s) => s.loading);
  const fetchStore = useRAGStore((s) => s.fetchStore);
  const updateStore = useRAGStore((s) => s.updateStore);
  const addToast = useUIStore((s) => s.addToast);

  const [activeTab, setActiveTab] = useState<TabId>('ingest');
  const [saving, setSaving] = useState(false);
  const pollRef = useRef<number | null>(null);

  useEffect(() => {
    if (id) fetchStore(id);
  }, [id, fetchStore]);

  useEffect(() => {
    if (!id || currentStore?.status !== 'processing') {
      if (pollRef.current) {
        clearInterval(pollRef.current);
        pollRef.current = null;
      }
      return;
    }

    pollRef.current = window.setInterval(async () => {
      try {
        const s = await ragApi.getRAGStatus(id);
        if (s.status !== 'processing') {
          if (pollRef.current) {
            clearInterval(pollRef.current);
            pollRef.current = null;
          }
          fetchStore(id);
        }
      } catch {
        if (pollRef.current) {
          clearInterval(pollRef.current);
          pollRef.current = null;
        }
      }
    }, 3000);

    return () => {
      if (pollRef.current) {
        clearInterval(pollRef.current);
        pollRef.current = null;
      }
    };
  }, [id, currentStore?.status, fetchStore]);

  const handleSaveConfig = async (config: Record<string, unknown>) => {
    if (!id) return;
    setSaving(true);
    try {
      await updateStore(id, { config });
      addToast('Configuration saved', 'success');
    } catch (err) {
      addToast((err as Error).message, 'error');
    } finally {
      setSaving(false);
    }
  };

  const handleTriggerExtraction = async () => {
    if (!id) return;
    try {
      await ragApi.triggerExtraction(id);
      addToast('Extraction started', 'success');
      if (id) fetchStore(id);
    } catch (err) {
      addToast((err as Error).message, 'error');
    }
  };

  const handleCancelExtraction = async () => {
    if (!id) return;
    try {
      await ragApi.cancelExtraction(id);
      addToast('Extraction stopped', 'success');
      if (id) fetchStore(id);
    } catch (err) {
      addToast((err as Error).message, 'error');
    }
  };

  const tabs = useMemo(
    () => ALL_TABS.filter((t) => !t.graphOnly || currentStore?.mode === 'graph'),
    [currentStore?.mode],
  );

  if (loading && !currentStore) {
    return (
      <div className="flex items-center justify-center h-full">
        <Loader2 className="animate-spin text-spotify-green" size={32} />
      </div>
    );
  }

  if (!currentStore) {
    return (
      <div className="flex items-center justify-center h-full text-spotify-silver">
        Knowledge base not found.
      </div>
    );
  }

  return (
    <>
      <TopBar title={currentStore.name}>
        <div className="flex items-center gap-3">
          <span className={`text-xs font-medium px-2 py-1 rounded-full ${
            currentStore.mode === 'vector'
              ? 'bg-blue-500/20 text-blue-300'
              : 'bg-spotify-green/20 text-spotify-green'
          }`}>
            {currentStore.mode === 'vector' ? 'Vector' : 'Graph'}
          </span>
          <span className={`text-xs font-medium capitalize px-2 py-1 rounded-full ${
            currentStore.status === 'ready'
              ? 'bg-spotify-green/20 text-spotify-green'
              : currentStore.status === 'processing'
                ? 'bg-spotify-yellow/20 text-spotify-yellow'
                : currentStore.status === 'error'
                  ? 'bg-spotify-red/20 text-spotify-red'
                  : 'bg-spotify-gray text-spotify-silver'
          }`}>
            {currentStore.status}
          </span>
          <Button variant="secondary" size="sm" onClick={() => navigate('/rag')}>
            <ArrowLeft size={14} /> Back
          </Button>
        </div>
      </TopBar>

      <div className="flex-1 overflow-y-auto">
        <div className="border-b border-spotify-gray">
          <div className="flex gap-0 px-6">
            {tabs.map((tab) => (
              <button
                key={tab.id}
                onClick={() => setActiveTab(tab.id)}
                className={`px-4 py-3 text-sm font-medium border-b-2 transition-colors ${
                  activeTab === tab.id
                    ? 'border-spotify-green text-spotify-white'
                    : 'border-transparent text-spotify-silver hover:text-spotify-white'
                }`}
              >
                {tab.label}
              </button>
            ))}
          </div>
        </div>

        <div className="p-6">
          {activeTab === 'ingest' && (
            <DataIngestionTab
              store={currentStore}
              onRefresh={() => id && fetchStore(id)}
            />
          )}
          {activeTab === 'extraction' && (
            <ExtractionConfigTab
              store={currentStore}
              mode={currentStore.mode}
              onSave={handleSaveConfig}
              onExtract={handleTriggerExtraction}
              onCancel={handleCancelExtraction}
              saving={saving}
            />
          )}
          {activeTab === 'graph' && (
            <GraphVisualizationTab
              store={currentStore}
              onRefresh={() => id && fetchStore(id)}
            />
          )}
          {activeTab === 'evaluation' && (
            <EvaluationTab store={currentStore} />
          )}
          {activeTab === 'playground' && (
            <QueryPlaygroundTab store={currentStore} />
          )}
        </div>
      </div>
    </>
  );
}
