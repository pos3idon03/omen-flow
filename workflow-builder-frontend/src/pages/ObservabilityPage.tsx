import { useCallback, useEffect, useState } from 'react';
import { Loader2, RefreshCw } from 'lucide-react';
import TopBar from '../components/layout/TopBar';
import SummaryCards from '../components/analytics/SummaryCards';
import TokenUsageChart from '../components/analytics/TokenUsageChart';
import UsageByModelChart from '../components/analytics/UsageByModelChart';
import TopWorkflowsChart from '../components/observability/TopWorkflowsChart';
import TopAgentsChart from '../components/observability/TopAgentsChart';
import OtherUsageChart from '../components/observability/OtherUsageChart';
import WorkflowListTable from '../components/observability/WorkflowListTable';
import AgentListTable from '../components/observability/AgentListTable';
import { useCanBuild } from '../hooks/useRole';
import LiveViewTable from '../components/observability/LiveViewTable';
import { useObservabilityStore, useAnyLoading, daysAgo, today } from '../stores/observabilityStore';

type TabId = 'overview' | 'live';

const TABS: { id: TabId; label: string }[] = [
  { id: 'overview', label: 'Overview' },
  { id: 'live', label: 'Live View' },
];

const LIVE_POLL_INTERVAL_MS = 5_000;

export default function ObservabilityPage() {
  const [activeTab, setActiveTab] = useState<TabId>('overview');

  const summary = useObservabilityStore((s) => s.summary);
  const tokenUsageOverTime = useObservabilityStore((s) => s.tokenUsageOverTime);
  const usageByModel = useObservabilityStore((s) => s.usageByModel);
  const usageByWorkflow = useObservabilityStore((s) => s.usageByWorkflow);
  const usageByAgent = useObservabilityStore((s) => s.usageByAgent);
  const usageOther = useObservabilityStore((s) => s.usageOther);
  const workflows = useObservabilityStore((s) => s.workflows);
  const workflowsTotal = useObservabilityStore((s) => s.workflowsTotal);
  const agents = useObservabilityStore((s) => s.agents);
  const agentsTotal = useObservabilityStore((s) => s.agentsTotal);

  const summaryLoading = useObservabilityStore((s) => s.summaryLoading);
  const tokenUsageLoading = useObservabilityStore((s) => s.tokenUsageLoading);
  const usageByModelLoading = useObservabilityStore((s) => s.usageByModelLoading);
  const usageByWorkflowLoading = useObservabilityStore((s) => s.usageByWorkflowLoading);
  const usageByAgentLoading = useObservabilityStore((s) => s.usageByAgentLoading);
  const usageOtherLoading = useObservabilityStore((s) => s.usageOtherLoading);
  const workflowsLoading = useObservabilityStore((s) => s.workflowsLoading);
  const agentsLoading = useObservabilityStore((s) => s.agentsLoading);

  const anyLoading = useAnyLoading();
  const error = useObservabilityStore((s) => s.error);
  const startDate = useObservabilityStore((s) => s.startDate);
  const endDate = useObservabilityStore((s) => s.endDate);
  const fetchAll = useObservabilityStore((s) => s.fetchAll);
  const setDateRange = useObservabilityStore((s) => s.setDateRange);

  const liveRuns = useObservabilityStore((s) => s.liveRuns);
  const liveRunsLoading = useObservabilityStore((s) => s.liveRunsLoading);
  const fetchLiveRuns = useObservabilityStore((s) => s.fetchLiveRuns);
  const forceStopRun = useObservabilityStore((s) => s.forceStopRun);
  const canBuild = useCanBuild();
  const forceStoppingThreadIds = useObservabilityStore((s) => s.forceStoppingThreadIds);

  const handleUpdate = useCallback(() => {
    fetchAll(startDate, endDate);
  }, [fetchAll, startDate, endDate]);

  useEffect(() => {
    const freshStart = daysAgo(7);
    const freshEnd = today();
    setDateRange(freshStart, freshEnd);
    fetchAll(freshStart, freshEnd);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (activeTab !== 'live') return;
    fetchLiveRuns();
    const id = setInterval(fetchLiveRuns, LIVE_POLL_INTERVAL_MS);
    return () => clearInterval(id);
  }, [activeTab, fetchLiveRuns]);

  return (
    <>
      <TopBar title="Observability">
        {activeTab === 'overview' && (
          <div className="flex items-center gap-3">
            <label className="flex items-center gap-1.5 text-xs text-spotify-silver">
              From
              <input
                type="date"
                value={startDate}
                onChange={(e) => setDateRange(e.target.value, endDate)}
                className="bg-spotify-gray border border-spotify-gray text-spotify-white text-xs rounded px-2 py-1.5 focus:outline-none focus:border-spotify-green"
              />
            </label>
            <label className="flex items-center gap-1.5 text-xs text-spotify-silver">
              To
              <input
                type="date"
                value={endDate}
                onChange={(e) => setDateRange(startDate, e.target.value)}
                className="bg-spotify-gray border border-spotify-gray text-spotify-white text-xs rounded px-2 py-1.5 focus:outline-none focus:border-spotify-green"
              />
            </label>
            <button
              onClick={handleUpdate}
              disabled={anyLoading}
              className="flex items-center gap-1.5 bg-spotify-green hover:bg-spotify-green/80 disabled:opacity-50 text-black text-xs font-semibold rounded px-3 py-1.5 transition-colors"
            >
              {anyLoading ? (
                <Loader2 className="animate-spin" size={14} />
              ) : (
                <RefreshCw size={14} />
              )}
              Update
            </button>
          </div>
        )}
      </TopBar>

      <div className="border-b border-spotify-gray">
        <div className="flex gap-0 px-6">
          {TABS.map((tab) => (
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

      {activeTab === 'overview' && (
        <div className="flex-1 overflow-y-auto p-4 md:p-6 flex flex-col gap-6">
          {error && (
            <div className="bg-spotify-red/10 border border-spotify-red/30 rounded-lg p-4">
              <p className="text-sm text-spotify-red">{error}</p>
            </div>
          )}

          <SummaryCards summary={summary} loading={summaryLoading} />
          <TokenUsageChart data={tokenUsageOverTime} loading={tokenUsageLoading} />
          <UsageByModelChart data={usageByModel} loading={usageByModelLoading} />
          <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
            <TopWorkflowsChart data={usageByWorkflow} loading={usageByWorkflowLoading} />
            <TopAgentsChart data={usageByAgent} loading={usageByAgentLoading} />
            <OtherUsageChart data={usageOther} loading={usageOtherLoading} />
          </div>
          <WorkflowListTable workflows={workflows} total={workflowsTotal} loading={workflowsLoading} />
          <AgentListTable agents={agents} total={agentsTotal} loading={agentsLoading} />
        </div>
      )}

      {activeTab === 'live' && (
        <div className="flex-1 overflow-y-auto p-4 md:p-6 flex flex-col gap-6">
          <LiveViewTable
            runs={liveRuns}
            loading={liveRunsLoading}
            stoppingIds={forceStoppingThreadIds}
            onForceStop={canBuild ? forceStopRun : undefined}
          />
        </div>
      )}
    </>
  );
}
