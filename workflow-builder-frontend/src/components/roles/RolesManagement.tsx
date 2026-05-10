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
    <section className="bg-spotify-darkgray rounded-xl border border-spotify-gray p-6">
      <h2 className="text-lg font-semibold text-spotify-white mb-1">
        Roles Management
      </h2>
      <p className="text-sm text-spotify-silver mb-6">
        Platform and workflow assignments are stored in the auth service. Operational roles below
        are local preview only (no backend yet).
      </p>

      <div className="flex gap-1 mb-6 border-b border-spotify-gray pb-px">
        {TABS.map((tab) => (
          <button
            key={tab.key}
            onClick={() => setActiveTab(tab.key)}
            className={`flex items-center gap-2 px-4 py-2.5 text-sm font-medium rounded-t-md transition-colors
              ${
                activeTab === tab.key
                  ? 'bg-spotify-gray text-spotify-white border-b-2 border-spotify-green'
                  : 'text-spotify-silver hover:text-spotify-white hover:bg-spotify-gray/50'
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
