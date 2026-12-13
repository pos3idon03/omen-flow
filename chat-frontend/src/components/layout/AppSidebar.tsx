import { useEffect, useState, useRef, useCallback } from 'react';
import { NavLink, useNavigate, useParams, type NavigateOptions } from 'react-router-dom';
import {
  Home,
  ClipboardCheck,
  MessageSquare,
  Loader2,
  User,
  Settings,
  LogOut,
  ChevronLeft,
  ChevronRight,
  X,
  Menu,
  Link2,
} from 'lucide-react';
import { useChatStore } from '../../stores/chatStore';
import { useApprovalStore } from '../../stores/approvalStore';
import { useAuthStore } from '../../stores/authStore';
import { useBotStore } from '../../stores/botStore';
import { useUIStore } from '../../stores/uiStore';
import { useDialog } from '../../hooks/useDialog';
import { listJobPositions } from '../../api/jobPositions';
import { getJobIcon, getIconColorHex } from '../../utils/jobIcons';
import type { JobPosition } from '../../types/workflow';

const NAV_ITEMS: readonly { to: string; label: string; icon: typeof Home; end: boolean; badge?: boolean }[] = [
  { to: '/', label: 'Home', icon: Home, end: true },
  { to: '/approvals', label: 'Approvals', icon: ClipboardCheck, end: false, badge: true },
  { to: '/threads', label: 'Threads', icon: MessageSquare, end: false },
];

const LINK_BASE =
  'flex items-center gap-3 px-3 py-2 rounded-lg text-sm font-medium transition-colors';
const LINK_ACTIVE = 'bg-spotify-lavender text-spotify-green font-semibold';
const LINK_INACTIVE =
  'text-spotify-silver hover:text-spotify-white hover:bg-spotify-gray/50';

/** On a phone the menu lies over the page. */
function closeOnPhone() {
  const { isMobile, setSidebarOpen } = useUIStore.getState();
  if (isMobile) setSidebarOpen(false);
}

function SidebarContent({ open }: { open: boolean }) {
  const navigate = useNavigate();
  const goTo = (...to: [path: string, options?: NavigateOptions]) => {
    navigate(...to);
    closeOnPhone();
  };
  const { positionId } = useParams<{ positionId?: string }>();
  const toGiveCount = useApprovalStore((s) => s.toGive.length);
  const runningConvs = useChatStore((s) => s.getRunningConversations());
  const switchConversation = useChatStore((s) => s.switchConversation);
  const user = useAuthStore((s) => s.user);
  const clearSession = useAuthStore((s) => s.clearSession);
  const addToast = useUIStore((s) => s.addToast);

  const waitingBots = useBotStore((s) => s.waiting);
  const fetchBots = useBotStore((s) => s.fetch);
  const hasRole = !!user?.platform_role;

  useEffect(() => {
    if (hasRole) void fetchBots();
  }, [hasRole, fetchBots]);

  const [jobPositions, setJobPositions] = useState<JobPosition[]>([]);
  const [loadingPositions, setLoadingPositions] = useState(false);
  const [userMenuOpen, setUserMenuOpen] = useState(false);
  const userMenuRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    setLoadingPositions(true);
    listJobPositions()
      .then((resp) => setJobPositions(resp.job_positions))
      .catch(() => setJobPositions([]))
      .finally(() => setLoadingPositions(false));
  }, []);

  useEffect(() => {
    function handleClickOutside(e: MouseEvent) {
      if (userMenuRef.current && !userMenuRef.current.contains(e.target as Node)) {
        setUserMenuOpen(false);
      }
    }
    document.addEventListener('mousedown', handleClickOutside);
    return () => document.removeEventListener('mousedown', handleClickOutside);
  }, []);

  const handleLogout = () => {
    setUserMenuOpen(false);
    clearSession();
    addToast('Logged out successfully', 'info');
    goTo('/signin');
  };

  const handleRunningThreadClick = (convId: string) => {
    switchConversation(convId);
    goTo(`/threads/${convId}`);
  };

  return (
    <>
      {/* In a low window this scrolls, and the account below stays in reach. */}
      <div className="min-h-0 flex-1 overflow-y-auto pt-1 pb-2">
        {/* Section 1: Navigation */}
        <nav className="px-2 space-y-0.5">
          {NAV_ITEMS.map(({ to, label, icon: Icon, end, badge }) => (
            <NavLink
              key={to}
              to={to}
              end={end}
              onClick={closeOnPhone}
              className={({ isActive }) =>
                `${LINK_BASE} ${isActive ? LINK_ACTIVE : LINK_INACTIVE}`
              }
            >
              <Icon size={18} className="shrink-0" />
              {open && (
                <>
                  <span className="flex-1 truncate">{label}</span>
                  {badge && toGiveCount > 0 && (
                    <span className="ml-auto inline-flex items-center justify-center min-w-[20px] h-5 px-1.5 rounded-full text-[11px] font-bold bg-spotify-red text-white">
                      {toGiveCount}
                    </span>
                  )}
                </>
              )}
              {!open && badge && toGiveCount > 0 && (
                <span className="absolute top-0.5 right-0.5 w-2 h-2 rounded-full bg-spotify-red" />
              )}
            </NavLink>
          ))}
        </nav>

        {/* Section 2: Positions */}
        <div className="mt-4 px-2">
          {open && (
            <h3 className="px-3 mb-1.5 text-[11px] font-semibold uppercase tracking-wider text-spotify-lightgray">
              Positions
            </h3>
          )}
          {loadingPositions ? (
            <div className="flex justify-center py-3">
              <Loader2 size={16} className="animate-spin text-spotify-lightgray" />
            </div>
          ) : (
            <div className="space-y-0.5">
              {jobPositions.map((jp) => {
                const isActive = positionId === jp.id;
                const JpIcon = getJobIcon(jp.icon);
                return (
                  <button
                    key={jp.id}
                    onClick={() => goTo(`/position/${jp.id}`)}
                    title={jp.name}
                    className={`${LINK_BASE} w-full text-left ${
                      isActive ? LINK_ACTIVE : LINK_INACTIVE
                    }`}
                  >
                    <div
                      className="w-7 h-7 rounded-full flex items-center justify-center shrink-0"
                      style={{ backgroundColor: getIconColorHex(jp.icon_color) }}
                    >
                      <JpIcon size={14} className="text-white" />
                    </div>
                    {open && <span className="flex-1 truncate">{jp.name}</span>}
                  </button>
                );
              })}
              {jobPositions.length === 0 && open && (
                <p className="px-3 py-2 text-xs text-spotify-lightgray">
                  No positions available
                </p>
              )}
            </div>
          )}
        </div>

        {/* Section 3: Running Threads */}
        {runningConvs.length > 0 && (
          <div className="mt-4 px-2">
            {open && (
              <h3 className="px-3 mb-1.5 text-[11px] font-semibold uppercase tracking-wider text-spotify-lightgray">
                Running Threads
              </h3>
            )}
            <div className="space-y-0.5">
              {runningConvs.map((conv) => (
                <button
                  key={conv.id}
                  onClick={() => handleRunningThreadClick(conv.id)}
                  title={conv.title}
                  className={`${LINK_BASE} w-full text-left text-spotify-silver hover:text-spotify-white hover:bg-spotify-gray/50`}
                >
                  <Loader2 size={14} className="shrink-0 animate-spin text-spotify-green" />
                  {open && (
                    <span className="flex-1 truncate text-xs">{conv.title}</span>
                  )}
                </button>
              ))}
            </div>
          </div>
        )}

      </div>

      {/* A bot that answers nobody yet */}
      {waitingBots.length > 0 && (
        <div className="shrink-0 px-2 pb-2">
          {waitingBots.map((service) => {
            const hint = `Finish connecting your ${service === 'slack' ? 'Slack' : 'Telegram'} bot`;
            return (
              <button
                key={service}
                type="button"
                aria-label={hint}
                title={open ? undefined : hint}
                onClick={() => goTo('/settings', { state: { section: 'accounts' } })}
                className={`${LINK_BASE} ${LINK_INACTIVE} relative min-h-[44px] w-full text-left`}
              >
                <Link2 size={18} className="shrink-0" />
                {open && <span className="flex-1">{hint}</span>}
                <span className={`h-2 w-2 shrink-0 rounded-full bg-spotify-red ${open ? '' : 'absolute right-1 top-1'}`} />
              </button>
            );
          })}
        </div>
      )}

      {/* User area */}
      <div className="shrink-0 px-3 py-3 border-t border-spotify-gray" ref={userMenuRef}>
        <div className="relative">
          <button
            type="button"
            aria-expanded={userMenuOpen}
            aria-label={user ? `Account of ${user.username}` : 'Account'}
            onClick={() => setUserMenuOpen((prev) => !prev)}
            className={`flex items-center gap-2.5 w-full rounded-lg px-2 py-2 transition-colors
              hover:bg-spotify-gray/50 ${open ? '' : 'justify-center'}`}
          >
            <div className="w-8 h-8 rounded-full bg-spotify-gray flex items-center justify-center shrink-0">
              <User size={16} className="text-spotify-silver" />
            </div>
            {open && user && (
              <div className="flex-1 text-left min-w-0">
                <p className="text-sm font-medium text-spotify-white truncate">
                  {user.username}
                </p>
                <p className="text-[11px] text-spotify-lightgray truncate">
                  {user.email}
                </p>
              </div>
            )}
          </button>

          {userMenuOpen && (
            <div
              className={`absolute ${open ? 'bottom-full left-0 mb-1 w-full' : 'left-full bottom-0 ml-2 w-48'}
                rounded-lg bg-white border border-spotify-gray shadow-xl z-50 py-1`}
            >
              <button
                onClick={() => {
                  setUserMenuOpen(false);
                  goTo('/settings');
                }}
                className="w-full flex items-center gap-3 px-4 py-2.5 text-sm text-spotify-silver
                  hover:text-spotify-white hover:bg-spotify-gray/60 transition-colors"
              >
                <Settings size={16} />
                Settings
              </button>
              <div className="mx-3 border-t border-spotify-gray" />
              <button
                onClick={handleLogout}
                className="w-full flex items-center gap-3 px-4 py-2.5 text-sm text-spotify-silver
                  hover:text-spotify-red hover:bg-spotify-gray/60 transition-colors"
              >
                <LogOut size={16} />
                Logout
              </button>
            </div>
          )}
        </div>
      </div>
    </>
  );
}

export default function AppSidebar() {
  const open = useUIStore((s) => s.sidebarOpen);
  const toggle = useUIStore((s) => s.toggleSidebar);
  const isMobile = useUIStore((s) => s.isMobile);
  const setSidebarOpen = useUIStore((s) => s.setSidebarOpen);
  const phoneMenu = useRef<HTMLElement>(null);
  const closeMenu = useCallback(() => setSidebarOpen(false), [setSidebarOpen]);
  useDialog(phoneMenu, isMobile && open, closeMenu);

  if (isMobile) {
    return (
      <>
        {open && (
          <div
            className="fixed inset-0 z-40 bg-black/30 backdrop-blur-sm"
            onClick={() => setSidebarOpen(false)}
          />
        )}
        <aside
          ref={phoneMenu}
          role="dialog"
          aria-modal="true"
          aria-label="Menu"
          tabIndex={-1}
          className={`fixed inset-y-0 left-0 z-50 w-72 focus:outline-none bg-white flex flex-col
            border-r border-spotify-gray transition-[transform,visibility] duration-200
            ${open ? 'translate-x-0' : '-translate-x-full invisible'}`}
        >
          <div className="flex items-center justify-between px-4 h-14 shrink-0 border-b border-spotify-gray">
            <span className="font-display text-lg font-bold tracking-wider text-spotify-white">
              OMEN
            </span>
            <button
              type="button"
              aria-label="Close the menu"
              onClick={() => setSidebarOpen(false)}
              className="-mr-3 flex h-11 w-11 items-center justify-center rounded-lg text-spotify-silver hover:text-spotify-white transition-colors"
            >
              <X size={18} />
            </button>
          </div>
          <SidebarContent open />
        </aside>
      </>
    );
  }

  return (
    <aside
      className={`h-full bg-white flex flex-col border-r border-spotify-gray
        transition-all duration-200 ${open ? 'w-60' : 'w-16'} shrink-0`}
    >
      <div className="flex items-center h-12 px-3 shrink-0">
        {open && (
          <span className="font-display text-lg font-bold tracking-wider text-spotify-white">
            OMEN
          </span>
        )}
        <button
          type="button"
          onClick={toggle}
          aria-label={open ? 'Collapse the sidebar' : 'Expand the sidebar'}
          className="ml-auto flex items-center justify-center p-1.5 rounded-lg text-spotify-lightgray hover:text-spotify-white
            hover:bg-spotify-gray/50 transition-colors"
        >
          {open ? <ChevronLeft size={16} /> : <ChevronRight size={16} />}
        </button>
      </div>
      <SidebarContent open={open} />
    </aside>
  );
}

export function MobileSidebarToggle() {
  const setSidebarOpen = useUIStore((s) => s.setSidebarOpen);
  return (
    <button
      type="button"
      aria-label="Open the menu"
      onClick={() => setSidebarOpen(true)}
      className="-my-1 flex h-11 w-11 items-center justify-center rounded-lg text-spotify-silver hover:text-spotify-white hover:bg-spotify-gray/50 transition-colors"
    >
      <Menu size={18} />
    </button>
  );
}
