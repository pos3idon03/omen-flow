import { Outlet } from 'react-router-dom';
import AppSidebar, { MobileSidebarToggle } from './AppSidebar';
import ToastContainer from '../shared/Toast';
import UnsentStops from '../shared/UnsentStops';
import { useRunningThreads } from '../../hooks/useRunningThreads';
import { useUIStore } from '../../stores/uiStore';

export default function AppLayout() {
  const isMobile = useUIStore((s) => s.isMobile);
  useRunningThreads();

  return (
    <div className="flex h-dvh overflow-hidden bg-spotify-black">
      <AppSidebar />
      <div className="flex-1 flex flex-col overflow-hidden min-w-0">
        {isMobile && (
          <div className="flex items-center gap-2 px-3 py-2 low:py-0.5 border-b border-spotify-gray shrink-0 bg-white">
            <MobileSidebarToggle />
            <span className="font-display text-sm font-bold tracking-wider text-spotify-white">
              OMEN
            </span>
          </div>
        )}
        <UnsentStops />
        <main className="relative flex-1 overflow-hidden">
          <Outlet />
        </main>
      </div>
      <ToastContainer />
    </div>
  );
}
