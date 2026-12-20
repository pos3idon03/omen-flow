import { useEffect, useRef, useState, useCallback } from 'react';
import { Application as PixiApplication } from 'pixi.js';
import { useCanBuild } from '../hooks/useRole';
import TopBar from '../components/layout/TopBar';
import Button from '../components/shared/Button';
import Input from '../components/shared/Input';
import TextArea from '../components/shared/TextArea';
import SaveError from '../components/shared/SaveError';
import { useDepartmentStore } from '../stores/departmentStore';
import { useUIStore } from '../stores/uiStore';
import { listOfficeJobPositions } from '../api/jobPositions';
import { getStatusStreamUrl } from '../api/office';
import OfficeRenderer, { type OfficeRendererHandle } from '../game/OfficeRenderer';
import type { AgentStatusEvent, Department, OfficeAgent } from '../types/department';
import type { OfficeJobPosition } from '../types/jobPosition';
import { Plus, Trash2, Edit3, ChevronRight, ChevronLeft, RefreshCw, Maximize2, Briefcase } from 'lucide-react';

const DEPT_COLORS = [
  '#4A90D9', '#E74C3C', '#2ECC71', '#9B59B6', '#F39C12',
  '#1ABC9C', '#E91E63', '#00BCD4', '#FF5722', '#607D8B',
];

export default function OfficePage() {
  const canBuild = useCanBuild();
  const addToast = useUIStore((s) => s.addToast);
  const rendererRef = useRef<OfficeRendererHandle | null>(null);
  const containerRef = useRef<HTMLDivElement | null>(null);
  const [app, setApp] = useState<PixiApplication | null>(null);

  const departments = useDepartmentStore((s) => s.departments);
  const fetchDepartments = useDepartmentStore((s) => s.fetchDepartments);
  const departmentsFailed = useDepartmentStore((s) => s.error);
  const createDepartment = useDepartmentStore((s) => s.createDepartment);
  const updateDepartment = useDepartmentStore((s) => s.updateDepartment);
  const deleteDepartment = useDepartmentStore((s) => s.deleteDepartment);

  const [jobPositions, setJobPositions] = useState<OfficeJobPosition[]>([]);
  const [panelOpen, setPanelOpen] = useState(() => !window.matchMedia?.('(max-width: 767px)').matches);
  const [formOpen, setFormOpen] = useState(false);
  const [editingDept, setEditingDept] = useState<Department | null>(null);
  const [formName, setFormName] = useState('');
  const [formDesc, setFormDesc] = useState('');
  const [formColor, setFormColor] = useState(DEPT_COLORS[0]);
  const [saveError, setSaveError] = useState('');

  const [positionsFailed, setPositionsFailed] = useState(false);

  const fetchPositions = useCallback(async () => {
    setPositionsFailed(false);
    try {
      const resp = await listOfficeJobPositions();
      if (!Array.isArray(resp?.job_positions)) throw new Error('The server sent no list of job positions.');
      setJobPositions(resp.job_positions);
    } catch {
      setJobPositions([]);
      setPositionsFailed(true);
    }
  }, []);

  const loadFailed = !!departmentsFailed || positionsFailed;
  const tryAgain = () => {
    void fetchDepartments();
    void fetchPositions();
  };

  useEffect(() => {
    fetchDepartments();
    fetchPositions();
  }, [fetchDepartments, fetchPositions]);

  // Initialize PixiJS Application imperatively (v8 uses async init)
  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;

    const pixiApp = new PixiApplication();
    let cancelled = false;

    pixiApp.init({
      resizeTo: el,
      background: 0x12121f,
      antialias: false,
      resolution: Math.min(window.devicePixelRatio || 1, 2),
      autoDensity: true,
    }).then(() => {
      if (cancelled) {
        pixiApp.destroy(true);
        return;
      }
      const canvas = pixiApp.canvas as HTMLCanvasElement;
      canvas.style.position = 'absolute';
      canvas.style.inset = '0';
      canvas.style.width = '100%';
      canvas.style.height = '100%';
      el.appendChild(canvas);
      setApp(pixiApp);
    });

    return () => {
      cancelled = true;
      try {
        const canvas = pixiApp.canvas as HTMLCanvasElement;
        if (canvas?.parentElement) canvas.parentElement.removeChild(canvas);
      } catch { /* canvas may already be removed */ }
      try {
        pixiApp.destroy(true, { children: true });
      } catch { /* app may not have finished init */ }
    };
  }, []);

  // Build synthetic agents from job positions
  const syntheticAgents: OfficeAgent[] = jobPositions.map((jp) => ({
    node_id: jp.id,
    node_name: jp.name,
    node_type: 'job_position' as const,
    workflow_id: '',
    workflow_name: `${jp.workflow_count} workflows, ${jp.agent_count} agents`,
    department_id: jp.department_id || '',
    description: jp.description,
  }));

  // SSE for agent status events
  useEffect(() => {
    const url = getStatusStreamUrl();
    let es: EventSource | null = null;
    try {
      es = new EventSource(url);
      es.onmessage = (event) => {
        try {
          const data = JSON.parse(event.data) as AgentStatusEvent;
          rendererRef.current?.handleAgentStatus(data);
        } catch { /* ignore parse errors */ }
      };
      es.onerror = () => {
        es?.close();
      };
    } catch { /* SSE not available */ }
    return () => es?.close();
  }, []);

  const handleRefresh = async () => {
    await fetchDepartments();
    await fetchPositions();
  };

  const handleFitView = () => {
    rendererRef.current?.fitCamera();
  };

  const openCreateForm = () => {
    setEditingDept(null);
    setFormName('');
    setFormDesc('');
    setFormColor(DEPT_COLORS[departments.length % DEPT_COLORS.length]);
    setSaveError('');
    setFormOpen(true);
  };

  const openEditForm = (dept: Department) => {
    setEditingDept(dept);
    setFormName(dept.name);
    setFormDesc(dept.description);
    setFormColor(dept.color);
    setSaveError('');
    setFormOpen(true);
  };

  const handleFormSave = async () => {
    if (!formName.trim()) return;
    setSaveError('');
    try {
      const fields = { name: formName.trim(), description: formDesc.trim(), color: formColor };
      if (editingDept) await updateDepartment(editingDept.id, fields);
      else await createDepartment({ ...fields, icon: '' });
    } catch (err) {
      setSaveError((err as Error).message);
      return;
    }
    setFormOpen(false);
    await fetchPositions();
  };

  const handleDelete = async (id: string) => {
    try {
      await deleteDepartment(id);
    } catch (err) {
      addToast((err as Error).message, 'error');
      return;
    }
    await fetchPositions();
  };

  return (
    <div className="flex flex-col h-full">
      <TopBar title="MyCompany Office">
        <div className="flex gap-2">
          <Button size="sm" variant="secondary" onClick={handleFitView}>
            <Maximize2 size={14} /> Fit View
          </Button>
          <Button size="sm" variant="secondary" onClick={handleRefresh}>
            <RefreshCw size={14} /> Refresh
          </Button>
        </div>
      </TopBar>

      <div className="flex-1 flex overflow-hidden relative">
        <div ref={containerRef} className="flex-1 relative">
          {!app && (
            <div className="absolute inset-0 flex items-center justify-center bg-[#12121f]">
              <div className="text-center space-y-2">
                <div className="w-6 h-6 border-2 border-indigo-500 border-t-transparent rounded-full animate-spin mx-auto" />
                <p className="text-xs text-slate-500">Loading office view...</p>
              </div>
            </div>
          )}
        </div>

        {app && (
          <OfficeRenderer
            ref={rendererRef}
            app={app}
            departments={departments}
            agents={syntheticAgents}
          />
        )}

        <button
          aria-label={panelOpen ? 'Hide the departments' : 'Show the departments'}
          onClick={() => setPanelOpen(!panelOpen)}
          className="absolute right-0 top-1/2 -translate-y-1/2 z-10 bg-spotify-gray hover:bg-spotify-line text-spotify-white p-1 rounded-l-md transition-all"
          style={{ right: panelOpen ? 'min(320px, 85vw)' : '0' }}
        >
          {panelOpen ? <ChevronRight size={16} /> : <ChevronLeft size={16} />}
        </button>

        {panelOpen && (
          <aside className="w-80 max-md:absolute max-md:inset-y-0 max-md:right-0 max-md:z-10 max-md:w-[85vw] max-md:shadow-2xl bg-spotify-darkgray border-l border-spotify-gray flex flex-col shrink-0 overflow-hidden">
            <div className="px-4 py-3 border-b border-spotify-gray flex items-center justify-between">
              <h2 className="text-sm font-bold text-spotify-white">Departments</h2>
              {canBuild && (
                <Button size="sm" onClick={openCreateForm}>
                  <Plus size={12} /> Add
                </Button>
              )}
            </div>

            <div className="flex-1 overflow-y-auto p-3 space-y-2">
              {formOpen && (
                <div className="bg-spotify-gray rounded-lg p-3 space-y-3 border border-spotify-line/30">
                  <p className="text-xs font-medium text-spotify-silver">
                    {editingDept ? 'Edit Department' : 'New Department'}
                  </p>
                  <Input
                    placeholder="Department name"
                    value={formName}
                    onChange={(e) => setFormName(e.target.value)}
                  />
                  <TextArea
                    placeholder="Description"
                    value={formDesc}
                    onChange={(e) => setFormDesc(e.target.value)}
                    rows={2}
                  />
                  <div className="flex flex-col gap-1.5">
                    <label className="text-sm text-spotify-silver font-medium">Color</label>
                    <div className="flex gap-2 flex-wrap">
                      {DEPT_COLORS.map((c) => (
                        <button
                          key={c}
                          onClick={() => setFormColor(c)}
                          className={`w-6 h-6 rounded-full border-2 transition-all ${
                            formColor === c ? 'border-white scale-110' : 'border-transparent'
                          }`}
                          style={{ backgroundColor: c }}
                        />
                      ))}
                      <input
                        type="color"
                        value={formColor}
                        onChange={(e) => setFormColor(e.target.value)}
                        className="w-6 h-6 rounded cursor-pointer bg-transparent border-0"
                        title="Custom color"
                      />
                    </div>
                  </div>
                  <SaveError text={saveError} />
                  <div className="flex gap-2 justify-end">
                    <Button size="sm" variant="secondary" onClick={() => setFormOpen(false)}>
                      Cancel
                    </Button>
                    <Button size="sm" onClick={handleFormSave} disabled={!formName.trim()}>
                      {editingDept ? 'Update' : 'Create'}
                    </Button>
                  </div>
                </div>
              )}

              {loadFailed && (
                <div role="alert" className="rounded-lg border border-spotify-gray bg-spotify-gray/40 p-3 text-center">
                  <p className="text-xs text-spotify-silver">The office could not be loaded.</p>
                  <Button size="sm" variant="secondary" className="mt-2" onClick={tryAgain}>
                    Try again
                  </Button>
                </div>
              )}

              {departments.length === 0 && !formOpen && !loadFailed && (
                <p className="text-xs text-spotify-lightgray text-center py-8">
                  No departments yet.{canBuild && ' Create one to organize your job positions.'}
                </p>
              )}

              {departments.map((dept) => {
                const deptPositions = jobPositions.filter(
                  (jp) => jp.department_id === dept.id,
                );
                return (
                  <div
                    key={dept.id}
                    className="bg-spotify-gray/50 rounded-lg p-3 border border-transparent hover:border-spotify-gray transition-colors"
                  >
                    <div className="flex items-center gap-2">
                      <div
                        className="w-3 h-3 rounded-full shrink-0"
                        style={{ backgroundColor: dept.color }}
                      />
                      <span className="text-sm text-spotify-white font-medium flex-1 truncate" title={dept.name}>
                        {dept.name}
                      </span>
                      <span className="text-[10px] text-spotify-lightgray">
                        {deptPositions.length}
                      </span>
                      {canBuild && (
                        <>
                          <button
                            aria-label={`Edit ${dept.name}`}
                            onClick={() => openEditForm(dept)}
                            className="text-spotify-silver hover:text-spotify-white p-1 transition-colors"
                          >
                            <Edit3 size={12} />
                          </button>
                          <button
                            aria-label={`Delete ${dept.name}`}
                            onClick={() => handleDelete(dept.id)}
                            className="text-spotify-silver hover:text-red-400 p-1 transition-colors"
                          >
                            <Trash2 size={12} />
                          </button>
                        </>
                      )}
                    </div>
                    {dept.description && (
                      <p className="text-[10px] text-spotify-lightgray mt-1 ml-5">
                        {dept.description}
                      </p>
                    )}
                    <div className="mt-2 ml-5">
                      {deptPositions.length === 0 ? (
                        <p className="text-[10px] text-spotify-lightgray italic">
                          No job positions assigned
                        </p>
                      ) : (
                        <div className="space-y-1">
                          {deptPositions.map((jp) => (
                            <div
                              key={jp.id}
                              className="flex items-center gap-1.5 text-[10px]"
                            >
                              <Briefcase size={8} className="text-spotify-silver shrink-0" />
                              <span className="text-spotify-silver truncate flex-1">
                                {jp.name}
                              </span>
                              <span className="text-spotify-lightgray text-[8px]">
                                {jp.workflow_count}W / {jp.agent_count}A
                              </span>
                            </div>
                          ))}
                        </div>
                      )}
                    </div>
                  </div>
                );
              })}
            </div>
          </aside>
        )}
      </div>
    </div>
  );
}
