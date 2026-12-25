import { useState, useCallback, useRef, useEffect } from 'react';
import { NavLink, Link, useLocation } from 'react-router-dom';
import type { LucideIcon } from 'lucide-react';
import {
  LayoutDashboard, Cpu, Wrench, Activity,
  ChevronLeft, ChevronRight, ChevronDown,
  FileText, Network, Building2, BookOpen, Settings,
  Database, Shield, Bot, LogOut, User, FlaskConical,
  Briefcase, GitCompareArrows, BrainCircuit, Workflow, Eye, ClipboardCheck, X, Sparkles, Plug,
} from 'lucide-react';
import { useAuthStore } from '../../stores/authStore';
import { useUIStore } from '../../stores/uiStore';
import Pop from '../shared/Pop';
import { ThemeButton } from '../shared/ThemeToggle';
import ChannelsSidebar from '../channels/ChannelsSidebar';
import { useIsAdmin } from '../../hooks/useRole';
import { useMediaQuery, MOBILE_QUERY } from '../../hooks/useMediaQuery';

interface NavItem {
  to: string;
  label: string;
  icon: LucideIcon;
  onlyAdmin?: boolean;
}

interface NavCategory {
  label: string;
  icon: LucideIcon;
  items: NavItem[];
}

type SidebarEntry = NavCategory | NavItem;

function isCategory(entry: SidebarEntry): entry is NavCategory {
  return 'items' in entry;
}

const sidebarEntries: SidebarEntry[] = [
  {
    label: 'LLM Hub',
    icon: BrainCircuit,
    items: [
      { to: '/llm-compare', label: 'LLM Compare', icon: GitCompareArrows },
      { to: '/llm-configs', label: 'LLM Configs', icon: Cpu },
      { to: '/llm-vendors', label: 'LLM Vendors', icon: Database },
    ],
  },
  {
    label: 'AI Automation',
    icon: Workflow,
    items: [
      { to: '/workflows', label: 'Workflows', icon: LayoutDashboard },
      { to: '/agents', label: 'Agents', icon: Bot },
      { to: '/job-positions', label: 'Job Positions', icon: Briefcase },
      { to: '/rag', label: 'Knowledge Graphs', icon: Network },
      { to: '/prompts', label: 'Prompts', icon: FileText },
      { to: '/skills', label: 'Skills', icon: Sparkles },
      { to: '/tools', label: 'Tools', icon: Wrench },
      { to: '/connected-apps', label: 'Connected apps', icon: Plug, onlyAdmin: true },
    ],
  },
  {
    label: 'AI Point of View',
    icon: Eye,
    items: [
      { to: '/observability', label: 'Observability', icon: Activity },
      { to: '/office', label: 'MyCompany Office', icon: Building2 },
      { to: '/simulator', label: 'Simulator', icon: FlaskConical },
    ],
  },
  { to: '/approvals', label: 'Approvals', icon: ClipboardCheck },
  { to: '/roles', label: 'Roles Management', icon: Shield },
  { to: '/settings', label: 'Settings', icon: Settings },
  { to: '/documentation', label: 'Documentation', icon: BookOpen },
];

const allCategoryLabels = sidebarEntries.filter(isCategory).map((c) => c.label);

const LINK_BASE = 'flex items-center gap-3 px-4 py-2 mx-2 rounded-md transition-colors text-sm font-medium';
const CHILD_LINK_BASE = 'flex items-center gap-3 pl-[46px] pr-4 py-2 mx-2 rounded-md transition-colors text-sm font-medium';
const LINK_ACTIVE = 'bg-accent-soft text-ink [&>svg]:text-accent-ink';
const LINK_INACTIVE = 'text-ink-muted hover:text-ink hover:bg-surface-sunken';

function NavItemLink({ item, sidebarOpen }: { item: NavItem; sidebarOpen: boolean }) {
  return (
    <NavLink
      to={item.to}
      title={sidebarOpen ? undefined : item.label}
      className={({ isActive }) =>
        `${LINK_BASE} ${isActive ? LINK_ACTIVE : LINK_INACTIVE}`
      }
    >
      <item.icon size={18} className="shrink-0" />
      {sidebarOpen && <span className="truncate">{item.label}</span>}
    </NavLink>
  );
}

interface CategoryGroupProps {
  category: NavCategory;
  sidebarOpen: boolean;
  expanded: boolean;
  onToggle: () => void;
}

/** A group of the collapsed sidebar. Its links open beside it, under the mouse or with a press. */
function CollapsedGroup({ category, hasActiveChild }: { category: NavCategory; hasActiveChild: boolean }) {
  const buttonRef = useRef<HTMLButtonElement>(null);
  /** Where the links are. The menu scrolls, so they would be cut off inside it. */
  const [at, setAt] = useState<{ top: number; left: number } | null>(null);

  const open = () => {
    const { top, right } = buttonRef.current!.getBoundingClientRect();
    setAt({ top, left: right });
  };
  const close = () => setAt(null);

  return (
    <div
      onMouseEnter={open}
      onMouseLeave={close}
      onBlur={(e) => {
        if (!e.currentTarget.contains(e.relatedTarget)) close();
      }}
      onKeyDown={(e) => {
        if (e.key !== 'Escape' || !at) return;
        buttonRef.current?.focus();
        close();
      }}
    >
      <button
        ref={buttonRef}
        type="button"
        // The mouse has opened it on its way here. A press of a key has no detail.
        onClick={(e) => (at && e.detail === 0 ? close() : open())}
        aria-expanded={!!at}
        className={`flex items-center justify-center w-full py-2.5 mx-0 px-0 transition-colors ${
          hasActiveChild ? 'text-ink' : 'text-ink-muted hover:text-ink'
        }`}
        title={category.label}
      >
        <category.icon size={20} className="shrink-0" />
      </button>
      {at && (
        <div className="fixed z-50 pl-2" style={at}>
          <Pop className="menu min-w-[180px] origin-top-left">
            <span className="block px-2.5 py-1.5 text-xs font-semibold text-ink-subtle">
              {category.label}
            </span>
            {category.items.map((item) => (
              <NavLink
                key={item.to}
                to={item.to}
                onClick={close}
                className={({ isActive }) =>
                  `menu-item ${isActive ? LINK_ACTIVE : ''}`
                }
              >
                <item.icon size={16} className="shrink-0" />
                <span>{item.label}</span>
              </NavLink>
            ))}
          </Pop>
        </div>
      )}
    </div>
  );
}

function CategoryGroup({ category, sidebarOpen, expanded, onToggle }: CategoryGroupProps) {
  const location = useLocation();
  const hasActiveChild = category.items.some((item) =>
    location.pathname.startsWith(item.to),
  );

  if (!sidebarOpen) return <CollapsedGroup category={category} hasActiveChild={hasActiveChild} />;

  return (
    <div>
      <button
        onClick={onToggle}
        aria-expanded={expanded}
        className={`${LINK_BASE} w-[calc(100%-1rem)] text-left ${
          hasActiveChild
            ? 'text-ink'
            : LINK_INACTIVE
        }`}
      >
        <category.icon size={18} className="shrink-0" />
        <span className="flex-1 truncate">{category.label}</span>
        <ChevronDown
          size={14}
          className={`shrink-0 text-ink-subtle transition-transform duration-200 ${
            expanded ? '' : '-rotate-90'
          }`}
        />
      </button>
      <div
        className={`overflow-hidden transition-all duration-200 ${
          expanded ? 'max-h-96 opacity-100' : 'invisible max-h-0 opacity-0'
        }`}
      >
        {category.items.map((item) => (
          <NavLink
            key={item.to}
            to={item.to}
            className={({ isActive }) =>
              `${CHILD_LINK_BASE} ${isActive ? LINK_ACTIVE : LINK_INACTIVE}`
            }
          >
            <item.icon size={16} className="shrink-0" />
            <span className="truncate">{item.label}</span>
          </NavLink>
        ))}
      </div>
    </div>
  );
}

export default function Sidebar() {
  const sidebarOpen = useUIStore((s) => s.sidebarOpen);
  const toggleSidebar = useUIStore((s) => s.toggleSidebar);
  const mobileNavOpen = useUIStore((s) => s.mobileNavOpen);
  const setMobileNavOpen = useUIStore((s) => s.setMobileNavOpen);
  const isMobile = useMediaQuery(MOBILE_QUERY);
  const location = useLocation();
  // On a phone the sidebar is a drawer, always with its names; the narrow strip of icons is for wider windows.
  const open = isMobile || sidebarOpen;
  const toggle = isMobile ? () => setMobileNavOpen(false) : toggleSidebar;

  // A link followed in the drawer closes it, and so does a window grown past a phone's.
  useEffect(() => {
    setMobileNavOpen(false);
  }, [location.pathname, isMobile, setMobileNavOpen]);
  const user = useAuthStore((s) => s.user);
  const clearSession = useAuthStore((s) => s.clearSession);
  const isAdmin = useIsAdmin();

  const [openCategories, setOpenCategories] = useState<Set<string>>(
    () => new Set(),
  );

  const toggleCategory = useCallback((label: string) => {
    setOpenCategories((prev) => {
      const next = new Set(prev);
      if (next.has(label)) next.delete(label);
      else next.add(label);
      return next;
    });
  }, []);

  const handleLogout = () => {
    clearSession();
    // Loads the page anew: the other stores still hold what this person has seen.
    window.location.replace('/signin');
  };

  return (
    <aside
      id="app-sidebar"
      className={`h-dvh bg-surface flex flex-col border-r border-line shrink-0 transition-all duration-200
        max-md:fixed max-md:inset-y-0 max-md:left-0 max-md:z-50 max-md:w-72 max-md:max-w-[85vw] max-md:shadow-modal
        ${mobileNavOpen ? 'max-md:translate-x-0' : 'max-md:-translate-x-full max-md:invisible'}
        ${open ? 'md:w-64' : 'md:w-16'}`}
    >
      <div className="flex items-center gap-3 px-4 h-16 border-b border-line">
        {open && (
          <Link
            to="/observability"
            className="font-semibold text-lg whitespace-nowrap text-ink hover:text-accent-ink transition-colors"
          >
            OMEN AWB
          </Link>
        )}
        <button
          type="button"
          onClick={toggle}
          aria-label={isMobile ? 'Close the menu' : open ? 'Collapse the sidebar' : 'Expand the sidebar'}
          className="ml-auto p-1 -m-1 text-ink-muted hover:text-ink transition-colors"
        >
          {isMobile ? <X size={20} /> : open ? <ChevronLeft size={18} /> : <ChevronRight size={18} />}
        </button>
      </div>

      <nav className="flex-1 py-2 flex flex-col gap-0.5 overflow-y-auto font-sans">
        {sidebarEntries.map((entry) =>
          isCategory(entry) ? (
            <CategoryGroup
              key={entry.label}
              category={isAdmin ? entry : { ...entry, items: entry.items.filter((item) => !item.onlyAdmin) }}
              sidebarOpen={open}
              expanded={openCategories.has(entry.label)}
              onToggle={() => toggleCategory(entry.label)}
            />
          ) : (
            <NavItemLink key={entry.to} item={entry} sidebarOpen={open} />
          ),
        )}

        <ChannelsSidebar collapsed={!open} />
      </nav>

      <div className="px-4 py-4 border-t border-line space-y-2">
        {user && (
          <div className={`flex items-center gap-2 ${open ? '' : 'justify-center'}`} title={user.email}>
            <div className="w-7 h-7 rounded-full bg-surface-sunken flex items-center justify-center shrink-0">
              <User size={14} className="text-ink-muted" />
            </div>
            {open && (
              <span className="text-xs font-medium text-ink-muted truncate">
                {user.username}
              </span>
            )}
          </div>
        )}
        <button
          type="button"
          onClick={handleLogout}
          title={open ? undefined : 'Sign out'}
          className={`flex items-center gap-2 w-full rounded-md px-2 py-2 text-sm text-ink-muted hover:text-ink hover:bg-surface-sunken transition-colors ${
            open ? '' : 'justify-center'
          }`}
        >
          <LogOut size={18} />
          {open && <span>Sign out</span>}
        </button>
        <div className={`flex items-center ${open ? 'justify-between px-2' : 'justify-center'}`}>
          {open && <p className="text-xs text-ink-subtle">v1.0.0</p>}
          <ThemeButton />
        </div>
      </div>
    </aside>
  );
}
