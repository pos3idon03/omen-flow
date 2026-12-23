import { useRef } from 'react';
import { Link, Outlet } from 'react-router-dom';
import { Menu } from 'lucide-react';
import Sidebar from './Sidebar';
import ToastContainer from '../shared/Toast';
import UnsentStops from '../shared/UnsentStops';
import { useUIStore } from '../../stores/uiStore';
import { useTableCards } from '../../hooks/useTableCards';

export default function AppLayout() {
  const mobileNavOpen = useUIStore((s) => s.mobileNavOpen);
  const setMobileNavOpen = useUIStore((s) => s.setMobileNavOpen);
  const rootRef = useRef<HTMLDivElement>(null);
  useTableCards(rootRef);

  return (
    <div ref={rootRef} className="flex h-dvh overflow-hidden bg-canvas">
      <Sidebar />
      {mobileNavOpen && (
        <div
          aria-hidden="true"
          onClick={() => setMobileNavOpen(false)}
          className="fixed inset-0 z-40 bg-scrim md:hidden"
        />
      )}
      <main className="flex-1 min-w-0 flex flex-col overflow-hidden">
        <div className="md:hidden flex items-center gap-3 h-12 px-3 border-b border-line bg-canvas shrink-0">
          <button
            type="button"
            onClick={() => setMobileNavOpen(true)}
            aria-label="Open the menu"
            aria-controls="app-sidebar"
            aria-expanded={mobileNavOpen}
            className="p-2 -m-1 rounded-md text-ink-muted hover:text-ink hover:bg-surface-sunken transition-colors"
          >
            <Menu size={20} />
          </button>
          <Link to="/observability" className="font-semibold text-ink">
            OMEN AWB
          </Link>
        </div>
        <UnsentStops />
        <Outlet />
      </main>
      <ToastContainer />
    </div>
  );
}
