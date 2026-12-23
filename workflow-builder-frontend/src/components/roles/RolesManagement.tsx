import { useState } from 'react';
import { Shield, GitBranch, CheckCircle2, Bot } from 'lucide-react';
import PlatformRolesTab from './PlatformRolesTab';
import WorkflowRolesTab from './WorkflowRolesTab';
import OperationalRolesTab from './OperationalRolesTab';
import AgentRolesTab from './AgentRolesTab';

type RoleTab = 'platform' | 'workflow' | 'operational' | 'agent';

const TABS: { key: RoleTab; label: string; icon: typeof Shield }[] = [
  { key: 'platform', label: 'Platform Roles', icon: Shield },
  { key: 'workflow', label: 'Workflow Roles', icon: GitBranch },
  { key: 'agent', label: 'Agent Roles', icon: Bot },
  { key: 'operational', label: 'Operational Roles', icon: CheckCircle2 },
];

export default function RolesManagement() {
  const [activeTab, setActiveTab] = useState<RoleTab>('platform');

  return (
    <section className="bg-surface rounded-lg border border-line p-6">
      <h2 className="text-lg font-semibold text-ink mb-1">
        Roles Management
      </h2>
      <p className="text-sm text-ink-muted mb-6">
        Who may build, who may use a workflow or an agent, and who reviews what waits for approval.
      </p>

      <div className="flex gap-1 mb-6 border-b border-line pb-px">
        {TABS.map((tab) => (
          <button
            key={tab.key}
            onClick={() => setActiveTab(tab.key)}
            className={`flex items-center gap-2 px-4 py-2.5 text-sm font-medium rounded-t-md transition-colors
              ${
                activeTab === tab.key
                  ? 'bg-surface-sunken text-ink border-b-2 border-accent'
                  : 'text-ink-muted hover:text-ink hover:bg-surface-sunken'
              }`}
          >
            <tab.icon size={16} />
            {tab.label}
          </button>
        ))}
      </div>

      {activeTab === 'platform' && <PlatformRolesTab />}
      {activeTab === 'workflow' && <WorkflowRolesTab />}
      {activeTab === 'agent' && <AgentRolesTab />}
      {activeTab === 'operational' && <OperationalRolesTab />}
    </section>
  );
}
