import { useEffect, useState, useCallback } from 'react';
import { useParams, useNavigate } from 'react-router-dom';
import { useUIStore } from '../stores/uiStore';
import * as agentApi from '../api/agents';
import type { StandaloneAgent } from '../types/agent';
import TopBar from '../components/layout/TopBar';
import Button from '../components/shared/Button';
import AgentConfigTabs from '../components/agents/AgentConfigTabs';
import AgentChatPanel from '../components/agents/AgentChatPanel';
import AgentChatSidebar from '../components/agents/AgentChatSidebar';
import type { PdfOcrMode } from '../api/execution';
import { ArrowLeft, Loader2, GripHorizontal } from 'lucide-react';

export default function AgentEditorPage() {
  const { id } = useParams<{ id: string }>();
  const navigate = useNavigate();
  const addToast = useUIStore((s) => s.addToast);

  const [agent, setAgent] = useState<StandaloneAgent | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState('');

  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [config, setConfig] = useState<Record<string, unknown>>({});
  const [departmentId, setDepartmentId] = useState('');

  const [splitPercent, setSplitPercent] = useState(66);
  const [dragging, setDragging] = useState(false);

  const [selectedThreadId, setSelectedThreadId] = useState<string | null>(null);
  const [sidebarRefreshKey, setSidebarRefreshKey] = useState(0);

  useEffect(() => {
    if (!id) return;
    let left = false;
    setLoading(true);
    agentApi
      .getAgent(id)
      .then((a) => {
        if (left) return;
        setAgent(a);
        setName(a.name);
        setDescription(a.description);
        setConfig(a.config);
        setDepartmentId(a.department_id || '');
      })
      .catch((err) => {
        if (left) return;
        addToast((err as Error).message, 'error');
        navigate('/agents');
      })
      .finally(() => { if (!left) setLoading(false); });
    return () => { left = true; };
  }, [id, addToast, navigate]);

  const handleSave = useCallback(async () => {
    if (!id || !name.trim()) return;
    setSaving(true);
    setSaveError('');
    try {
      const updated = await agentApi.updateAgent(id, {
        name: name.trim(),
        description: description.trim(),
        config,
      });
      setAgent(updated);
      addToast('Agent saved', 'success');
    } catch (err) {
      setSaveError((err as Error).message);
    } finally {
      setSaving(false);
    }
  }, [id, name, description, config, addToast]);

  const handleMouseDown = useCallback((e: React.MouseEvent) => {
    e.preventDefault();
    setDragging(true);
  }, []);

  useEffect(() => {
    if (!dragging) return;
    const handleMouseMove = (e: MouseEvent) => {
      const container = document.getElementById('agent-editor-container');
      if (!container) return;
      const rect = container.getBoundingClientRect();
      const pct = ((e.clientY - rect.top) / rect.height) * 100;
      setSplitPercent(Math.min(85, Math.max(30, pct)));
    };
    const handleMouseUp = () => setDragging(false);
    document.addEventListener('mousemove', handleMouseMove);
    document.addEventListener('mouseup', handleMouseUp);
    return () => {
      document.removeEventListener('mousemove', handleMouseMove);
      document.removeEventListener('mouseup', handleMouseUp);
    };
  }, [dragging]);

  const handleNewChat = useCallback(() => {
    setSelectedThreadId(null);
  }, []);

  const handleSelectThread = useCallback((threadId: string) => {
    setSelectedThreadId(threadId);
  }, []);

  const handleThreadChange = useCallback((threadId: string | null) => {
    setSelectedThreadId(threadId);
    if (threadId) {
      setSidebarRefreshKey((k) => k + 1);
    }
  }, []);

  if (loading) {
    return (
      <>
        <TopBar title="Agent Editor" />
        <div className="flex items-center justify-center h-64">
          <Loader2 className="animate-spin text-spotify-green" size={32} />
        </div>
      </>
    );
  }

  if (!agent) return null;

  const pdfOcrMode: PdfOcrMode =
    config.pdf_ocr_mode === 'pymupdf' || config.pdf_ocr_mode === 'markitdown' || config.pdf_ocr_mode === 'llm_ocr'
      ? config.pdf_ocr_mode
      : 'paddleocr';

  return (
    <>
      <TopBar title={agent.name || 'Agent Editor'}>
        <Button variant="ghost" size="sm" onClick={() => navigate('/agents')}>
          <ArrowLeft size={14} /> Back to Agents
        </Button>
      </TopBar>

      <div className="flex-1 flex overflow-hidden">
        <AgentChatSidebar
          agentId={agent.id}
          activeThreadId={selectedThreadId}
          onSelect={handleSelectThread}
          onNewChat={handleNewChat}
          refreshKey={sidebarRefreshKey}
        />

        <div
          id="agent-editor-container"
          className="flex-1 flex flex-col overflow-hidden"
          style={{ userSelect: dragging ? 'none' : 'auto' }}
        >
          <div
            className="overflow-y-auto p-6"
            style={{ height: `${splitPercent}%` }}
          >
            <AgentConfigTabs
              name={name}
              description={description}
              config={config}
              onNameChange={setName}
              onDescriptionChange={setDescription}
              onConfigChange={setConfig}
              onSave={handleSave}
              saving={saving}
              saveError={saveError}
            />
          </div>

          <div
            onMouseDown={handleMouseDown}
            className={`h-2 flex items-center justify-center cursor-row-resize shrink-0 transition-colors
              ${dragging ? 'bg-spotify-green/30' : 'bg-spotify-gray hover:bg-spotify-gray/80'}`}
          >
            <GripHorizontal size={14} className="text-spotify-lightgray" />
          </div>

          <div
            className="overflow-hidden p-4 pt-2"
            style={{ height: `${100 - splitPercent}%` }}
          >
            <AgentChatPanel
              agentId={agent.id}
              pdfOcrMode={pdfOcrMode}
              selectedThreadId={selectedThreadId}
              onThreadChange={handleThreadChange}
            />
          </div>
        </div>
      </div>
    </>
  );
}
