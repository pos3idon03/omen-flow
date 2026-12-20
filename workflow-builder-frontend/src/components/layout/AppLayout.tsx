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
    <div ref={rootRef} className="flex h-dvh overflow-hidden bg-spotify-black">
      <Sidebar />
      {mobileNavOpen && (
        <div
          aria-hidden="true"
          onClick={() => setMobileNavOpen(false)}
          className="fixed inset-0 z-40 bg-black/40 backdrop-blur-[1px] md:hidden"
        />
      )}
      <main className="flex-1 min-w-0 flex flex-col overflow-hidden">
        <div className="md:hidden flex items-center gap-3 h-12 px-3 border-b border-spotify-gray bg-spotify-black shrink-0">
          <button
            type="button"
            onClick={() => setMobileNavOpen(true)}
            aria-label="Open the menu"
            aria-controls="app-sidebar"
            aria-expanded={mobileNavOpen}
            className="p-2 -m-1 rounded-md text-spotify-silver hover:text-spotify-white hover:bg-spotify-gray/50 transition-colors"
          >
            <Menu size={20} />
          </button>
          <Link to="/observability" className="font-display font-bold tracking-wider text-spotify-white">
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
