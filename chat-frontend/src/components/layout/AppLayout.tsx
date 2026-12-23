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
    <div className="flex h-dvh overflow-hidden bg-canvas">
      <AppSidebar />
      <div className="flex-1 flex flex-col overflow-hidden min-w-0">
        {isMobile && (
          <div className="flex items-center gap-2 px-3 py-2 low:py-0.5 border-b border-line shrink-0 bg-surface">
            <MobileSidebarToggle />
            <span className="text-sm font-semibold text-ink">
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
