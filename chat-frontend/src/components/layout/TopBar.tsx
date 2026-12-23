import { NavLink } from 'react-router-dom';
import { Home, MessageSquare, ClipboardCheck, Settings } from 'lucide-react';
import UserMenu from './UserMenu';
import { useUIStore } from '../../stores/uiStore';

const navItems = [
  { to: '/', label: 'Home', icon: Home, end: true },
  { to: '/chat', label: 'Chat', icon: MessageSquare, end: false },
  { to: '/approvals', label: 'Approvals', icon: ClipboardCheck, end: false },
] as const;

function DesktopTopBar() {
  return (
    <header className="h-11 flex items-center px-5 bg-surface border-b border-line shrink-0">
      <span className="text-lg font-semibold mr-6 text-ink">OMEN</span>
      <nav className="flex items-center gap-1 font-sans">
        {navItems.map(({ to, label, icon: Icon, end }) => (
          <NavLink
            key={to}
            to={to}
            end={end}
            className={({ isActive }) =>
              `flex items-center gap-2 px-4 py-2 rounded-full text-sm font-medium transition-colors ${
                isActive
                  ? 'bg-accent-soft text-ink [&>svg]:text-accent-ink'
                  : 'text-ink-muted hover:text-ink hover:bg-surface-sunken'
              }`
            }
          >
            <Icon size={16} />
            {label}
          </NavLink>
        ))}
      </nav>

      <div className="ml-auto">
        <UserMenu />
      </div>
    </header>
  );
}

function MobileTopBar() {
  return (
    <header className="h-11 flex items-center px-4 bg-surface border-b border-line shrink-0">
      <span className="text-lg font-semibold text-ink">OMEN</span>
      <div className="ml-auto">
        <UserMenu />
      </div>
    </header>
  );
}

const mobileNavItems = [
  ...navItems,
  { to: '/settings', label: 'Settings', icon: Settings, end: false },
] as const;

export function MobileBottomNav() {
  return (
    <nav className="fixed bottom-0 left-0 right-0 z-50 bg-surface border-t border-line pb-safe">
      <div className="flex items-center justify-around h-14">
        {mobileNavItems.map(({ to, label, icon: Icon, end }) => (
          <NavLink
            key={to}
            to={to}
            end={end}
            className={({ isActive }) =>
              `flex flex-col items-center justify-center gap-0.5 px-3 py-1.5 rounded-lg transition-colors ${
                isActive
                  ? 'text-accent-ink'
                  : 'text-ink-muted active:text-ink'
              }`
            }
          >
            <Icon size={20} />
            <span className="text-xs font-medium">{label}</span>
          </NavLink>
        ))}
      </div>
    </nav>
  );
}

export default function TopBar() {
  const isMobile = useUIStore((s) => s.isMobile);
  return isMobile ? <MobileTopBar /> : <DesktopTopBar />;
}
