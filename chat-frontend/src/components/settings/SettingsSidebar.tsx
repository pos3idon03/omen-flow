import { User, Lock, Palette, Shield, Link2, ChevronLeft, ChevronRight, Settings } from 'lucide-react';
import { useUIStore } from '../../stores/uiStore';

export type SettingsSection = 'profile' | 'appearance' | 'accounts' | 'password' | '2fa';

const NAV_ITEMS: { key: SettingsSection; label: string; shortLabel: string; icon: typeof User }[] = [
  { key: 'profile', label: 'Profile', shortLabel: 'Profile', icon: User },
  { key: 'appearance', label: 'Appearance', shortLabel: 'Appearance', icon: Palette },
  { key: 'accounts', label: 'Connected Accounts', shortLabel: 'Accounts', icon: Link2 },
  { key: 'password', label: 'Change Password', shortLabel: 'Password', icon: Lock },
  { key: '2fa', label: 'Two-Factor Auth', shortLabel: '2FA', icon: Shield },
];

interface SettingsSidebarProps {
  activeSection: SettingsSection;
  onSelect: (section: SettingsSection) => void;
  collapsed: boolean;
  onToggleCollapse: () => void;
}

function MobileSettingsTabs({ activeSection, onSelect }: Pick<SettingsSidebarProps, 'activeSection' | 'onSelect'>) {
  return (
    <div className="overflow-x-auto border-b border-line bg-surface shrink-0">
      <nav className="flex items-center gap-1 px-3 py-2 min-w-max">
        {NAV_ITEMS.map((item) => {
          const isActive = activeSection === item.key;
          return (
            <button
              key={item.key}
              type="button"
              onClick={() => onSelect(item.key)}
              aria-current={isActive ? 'true' : undefined}
              className={`flex min-h-[44px] items-center gap-1.5 px-3 py-2 rounded-md text-xs font-medium whitespace-nowrap transition-colors ${
                isActive
                  ? 'bg-accent-soft text-ink'
                  : 'text-ink-muted hover:text-ink bg-surface-sunken'
              }`}
            >
              <item.icon size={14} className="shrink-0" />
              {item.shortLabel}
            </button>
          );
        })}
      </nav>
    </div>
  );
}

export { MobileSettingsTabs };

export default function SettingsSidebar({
  activeSection,
  onSelect,
  collapsed,
  onToggleCollapse,
}: SettingsSidebarProps) {
  const isMobile = useUIStore((s) => s.isMobile);

  if (isMobile) return null;

  return (
    <aside
      className={`h-full bg-surface flex flex-col border-r border-line
        transition-all duration-200 shrink-0 ${collapsed ? 'w-16' : 'w-56'}`}
    >
      <div className="flex items-center gap-2 px-4 h-14 border-b border-line">
        {!collapsed && (
          <>
            <Settings size={18} className="text-accent-ink shrink-0" />
            <span className="font-semibold text-sm whitespace-nowrap text-ink">
              Settings
            </span>
          </>
        )}
        <button
          type="button"
          onClick={onToggleCollapse}
          aria-label={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
          className="ml-auto text-ink-muted hover:text-ink transition-colors p-1 rounded-md hover:bg-surface-sunken"
        >
          {collapsed ? <ChevronRight size={18} /> : <ChevronLeft size={18} />}
        </button>
      </div>

      <nav className="flex-1 py-3 flex flex-col gap-0.5 overflow-y-auto">
        {NAV_ITEMS.map((item) => {
          const isActive = activeSection === item.key;
          return (
            <button
              key={item.key}
              type="button"
              onClick={() => onSelect(item.key)}
              title={collapsed ? item.label : undefined}
              className={`flex items-center gap-3 mx-2 rounded-md transition-colors text-sm font-medium
                ${collapsed ? 'justify-center px-0 py-2.5' : 'px-3 py-2.5'}
                ${isActive
                  ? 'bg-accent-soft text-ink [&>svg]:text-accent-ink'
                  : 'text-ink-muted hover:text-ink hover:bg-surface-sunken'
                }`}
            >
              <item.icon size={20} className="shrink-0" />
              {!collapsed && <span className="truncate">{item.label}</span>}
            </button>
          );
        })}
      </nav>
    </aside>
  );
}
