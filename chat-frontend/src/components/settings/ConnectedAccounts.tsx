import { useState, useEffect, useCallback, useMemo } from 'react';
import {
  Unlink,
  ExternalLink,
  Loader2,
  CheckCircle2,
  Search,
  RefreshCw,
  Zap,
} from 'lucide-react';
import {
  getNangoStatus,
  nangoAuthStart,
  nangoSaveConnection,
  nangoDisconnect,
  type OAuthConnection,
} from '../../api/userOAuth';
import {
  getTriggerStatus,
  activateTrigger,
  deactivateTrigger,
  type UserTriggerStatusItem,
} from '../../api/userTriggers';
import {
  ACCOUNT_CATEGORIES,
  ALL_CATEGORIZED_TOOLS,
  TRIGGER_ELIGIBLE_TOOLS,
  formatAccountName,
} from '../../types/connectedAccount';
import BrandIcon from '../shared/BrandIcon';
import { useUIStore } from '../../stores/uiStore';
import { getRuntimeConfig } from '../../utils/runtimeConfig';

export default function ConnectedAccounts() {
  const [connections, setConnections] = useState<OAuthConnection[]>([]);
  const [triggerStatuses, setTriggerStatuses] = useState<UserTriggerStatusItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [actionLoading, setActionLoading] = useState<string | null>(null);
  const [triggerLoading, setTriggerLoading] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [search, setSearch] = useState('');
  const [selectedCategory, setSelectedCategory] = useState<string | null>(null);

  const fetchStatus = useCallback(async () => {
    try {
      const [status, triggers] = await Promise.all([
        getNangoStatus(),
        getTriggerStatus(),
      ]);
      setConnections(status);
      setTriggerStatuses(triggers.triggers);
    } catch {
      setError('Failed to load connection status');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    fetchStatus();
  }, [fetchStatus]);

  useEffect(() => {
    const onFocus = () => fetchStatus();
    window.addEventListener('focus', onFocus);
    return () => window.removeEventListener('focus', onFocus);
  }, [fetchStatus]);

  const filteredConnections = useMemo(() => {
    const q = search.toLowerCase().trim();
    if (!q) return connections;
    return connections.filter(
      (c) =>
        c.label.toLowerCase().includes(q) ||
        c.source_tool.toLowerCase().includes(q),
    );
  }, [connections, search]);

  const groupedCategories = useMemo(() => {
    const bySource = new Map<string, OAuthConnection>();
    for (const c of filteredConnections) {
      bySource.set(c.source_tool.toLowerCase(), c);
    }

    const sections: {
      key: string;
      label: string;
      connections: OAuthConnection[];
    }[] = [];

    for (const cat of ACCOUNT_CATEGORIES) {
      const catConns = cat.tools
        .map((t) => bySource.get(t))
        .filter((c): c is OAuthConnection => !!c);
      if (catConns.length > 0)
        sections.push({ key: cat.key, label: cat.label, connections: catConns });
    }

    const uncategorized = filteredConnections.filter(
      (c) => !ALL_CATEGORIZED_TOOLS.has(c.source_tool.toLowerCase()),
    );
    if (uncategorized.length > 0)
      sections.push({
        key: 'other',
        label: 'Other',
        connections: uncategorized,
      });

    return sections;
  }, [filteredConnections]);

  const isSearching = search.trim().length > 0;

  const activeCategory = useMemo(() => {
    if (selectedCategory) return selectedCategory;
    return groupedCategories[0]?.key ?? null;
  }, [selectedCategory, groupedCategories]);

  const displayedConnections = useMemo(() => {
    if (isSearching) return filteredConnections;
    const section = groupedCategories.find((s) => s.key === activeCategory);
    return section?.connections ?? [];
  }, [isSearching, filteredConnections, groupedCategories, activeCategory]);

  const selectedLabel = useMemo(() => {
    if (isSearching) return 'Search Results';
    const section = groupedCategories.find((s) => s.key === activeCategory);
    return section?.label ?? '';
  }, [isSearching, groupedCategories, activeCategory]);

  const connectedCount = connections.filter((c) => c.connected).length;

  const isConnected = (sourceTool: string) =>
    connections.some((c) => c.source_tool === sourceTool && c.connected);

  const handleConnect = async (conn: OAuthConnection) => {
    setActionLoading(conn.source_tool);
    setError(null);
    try {
      const { session_token } = await nangoAuthStart(conn.source_tool);

      const nangoModule = await import('@nangohq/frontend');
      const Nango = nangoModule.default;
      const nangoApiUrl =
        getRuntimeConfig('VITE_NANGO_PUBLIC_URL') || 'http://localhost:3003';
      const nangoConnectUrl =
        getRuntimeConfig('VITE_NANGO_CONNECT_URL') || 'http://localhost:3009';

      const nango = new Nango({ host: nangoApiUrl });
      const connectUI = nango.openConnectUI({
        baseURL: nangoConnectUrl,
        apiURL: nangoApiUrl,
        onEvent: async (
          event: import('@nangohq/frontend').ConnectUIEvent,
        ) => {
          if (event.type === 'connect') {
            try {
              await nangoSaveConnection(
                conn.source_tool,
                event.payload.connectionId,
              );
              setConnections((prev) =>
                prev.map((c) =>
                  c.source_tool === conn.source_tool
                    ? { ...c, connected: true }
                    : c,
                ),
              );
            } catch (err) {
              setError(
                err instanceof Error
                  ? err.message
                  : 'Failed to save connection',
              );
            }
          }
          if (event.type === 'close') {
            setActionLoading(null);
          }
        },
      });
      connectUI.setSessionToken(session_token);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : 'Failed to start authorization',
      );
      setActionLoading(null);
    }
  };

  const handleDisconnect = async (sourceTool: string) => {
    setActionLoading(sourceTool);
    setError(null);
    try {
      await nangoDisconnect(sourceTool);
      setConnections((prev) =>
        prev.map((c) =>
          c.source_tool === sourceTool
            ? { ...c, connected: false, connected_at: undefined }
            : c,
        ),
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to disconnect');
    } finally {
      setActionLoading(null);
    }
  };

  const triggerStatusMap = useMemo(() => {
    const map = new Map<string, UserTriggerStatusItem>();
    for (const t of triggerStatuses) {
      map.set(t.service, t);
    }
    return map;
  }, [triggerStatuses]);

  const handleTriggerToggle = async (sourceTool: string) => {
    const service = TRIGGER_ELIGIBLE_TOOLS[sourceTool];
    if (!service) return;

    setTriggerLoading(sourceTool);
    setError(null);
    try {
      const status = triggerStatusMap.get(service);
      if (status?.is_active) {
        await deactivateTrigger(service);
        setTriggerStatuses((prev) =>
          prev.map((t) =>
            t.service === service ? { ...t, is_active: false, channel_id: null } : t,
          ),
        );
      } else {
        const result = await activateTrigger(service);
        setTriggerStatuses((prev) =>
          prev.map((t) =>
            t.service === service
              ? { ...t, is_active: true, channel_id: result.channel_id }
              : t,
          ),
        );
      }
    } catch (err) {
      setError(
        err instanceof Error ? err.message : 'Failed to toggle trigger',
      );
    } finally {
      setTriggerLoading(null);
    }
  };

  const isMobile = useUIStore((s) => s.isMobile);

  if (loading) {
    return (
      <div className="flex items-center justify-center py-12">
        <Loader2 size={24} className="animate-spin text-spotify-green" />
      </div>
    );
  }

  return (
    <div className="flex flex-col h-full">
      {/* Summary bar */}
      <div className="flex items-center justify-between mb-4">
        <p className="text-xs text-spotify-lightgray">
          Connect your accounts so workflows can act on your behalf.{' '}
          <span className="text-spotify-green font-medium">
            {connectedCount}
          </span>{' '}
          of {connections.length} connected.
        </p>
        <button
          type="button"
          onClick={() => {
            setLoading(true);
            fetchStatus();
          }}
          className="flex items-center gap-1 text-xs text-spotify-silver hover:text-spotify-white transition-colors"
        >
          <RefreshCw size={12} /> Refresh
        </button>
      </div>

      {error && (
        <div className="text-xs text-spotify-red bg-red-50 border border-red-200 rounded-lg px-3 py-2 mb-4">
          {error}
        </div>
      )}

      {/* Main layout: category tabs + content */}
      <div className="flex flex-col flex-1 min-h-0">
        {/* Category horizontal tabs + search */}
        <div className="flex items-center gap-2 border-b border-spotify-gray pb-3 mb-4 flex-wrap">
          <div className="relative mr-2">
            <Search
              size={14}
              className="absolute left-2.5 top-1/2 -translate-y-1/2 text-spotify-lightgray"
            />
            <input
              type="text"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search..."
              className="pl-8 pr-3 py-1.5 text-xs bg-spotify-black border border-spotify-gray rounded-lg
                         text-spotify-white placeholder-spotify-lightgray
                         focus:outline-none focus:border-spotify-green focus:ring-1 focus:ring-spotify-green
                         transition-colors w-full md:w-44"
            />
          </div>
          <nav
            className="flex items-center gap-1 flex-wrap"
            data-testid="category-sidebar"
          >
            {groupedCategories.map((section) => {
              const sectionConnected = section.connections.filter(
                (c) => c.connected,
              ).length;
              return (
                <button
                  key={section.key}
                  type="button"
                  onClick={() => {
                    setSelectedCategory(section.key);
                    setSearch('');
                  }}
                  data-testid={`category-${section.key}`}
                  className={`flex items-center gap-1.5 px-3 py-1.5 rounded-full text-xs font-medium transition-colors ${
                    !isSearching && activeCategory === section.key
                      ? 'bg-spotify-green text-white'
                      : 'text-spotify-silver hover:text-spotify-white bg-spotify-gray/50 hover:bg-spotify-gray'
                  }`}
                >
                  <span>{section.label}</span>
                  <span
                    className={`text-[10px] px-1.5 py-0.5 rounded-full ${
                      !isSearching && activeCategory === section.key
                        ? 'bg-white/20 text-white'
                        : sectionConnected > 0
                          ? 'bg-spotify-green/10 text-spotify-green'
                          : 'bg-spotify-gray text-spotify-lightgray'
                    }`}
                  >
                    {sectionConnected}/{section.connections.length}
                  </span>
                </button>
              );
            })}
          </nav>
        </div>

        {/* Content area */}
        <div className="flex-1 overflow-y-auto">
          {displayedConnections.length === 0 ? (
            <div className="flex items-center justify-center h-32 text-sm text-spotify-lightgray">
              {isSearching
                ? 'No accounts match your search.'
                : 'No accounts in this category.'}
            </div>
          ) : (
            <>
              <div className="pb-2 flex items-center gap-2">
                <h3 className="text-sm font-semibold text-spotify-white">
                  {selectedLabel}
                </h3>
                <span className="text-[10px] text-spotify-lightgray">
                  {displayedConnections.length}{' '}
                  {displayedConnections.length === 1 ? 'account' : 'accounts'}
                </span>
              </div>

              {isMobile ? (
                <div className="space-y-2">
                  {displayedConnections.map((conn) => {
                    const connected = isConnected(conn.source_tool);
                    const isLoading = actionLoading === conn.source_tool;
                    const triggerService = TRIGGER_ELIGIBLE_TOOLS[conn.source_tool];
                    const triggerStatus = triggerService
                      ? triggerStatusMap.get(triggerService)
                      : undefined;
                    const isTriggerEligible = !!triggerService;
                    const isTriggerActive = triggerStatus?.is_active ?? false;
                    const isTriggerToggling = triggerLoading === conn.source_tool;
                    return (
                      <div
                        key={conn.source_tool}
                        className="rounded-lg border border-spotify-gray/50 bg-spotify-black/30 p-3 space-y-2"
                      >
                        <div className="flex items-center justify-between">
                          <span className="flex items-center gap-2 text-xs font-medium text-spotify-white">
                            <BrandIcon name={conn.source_tool} size={14} className="shrink-0 opacity-80" />
                            {formatAccountName(conn.source_tool)}
                          </span>
                          <div className="flex items-center gap-2">
                            {isTriggerEligible && (
                              <button
                                type="button"
                                onClick={() => handleTriggerToggle(conn.source_tool)}
                                disabled={!connected || isTriggerToggling}
                                title={
                                  !connected
                                    ? 'Connect account first'
                                    : isTriggerActive
                                      ? 'Deactivate trigger'
                                      : 'Activate trigger'
                                }
                                className="inline-flex items-center gap-1 text-[10px]"
                              >
                                <Zap
                                  size={12}
                                  className={
                                    isTriggerActive
                                      ? 'text-spotify-green'
                                      : 'text-spotify-lightgray'
                                  }
                                />
                                <span
                                  className={`relative inline-flex h-3.5 w-6 shrink-0 items-center rounded-full transition-colors
                                    ${!connected ? 'opacity-30' : ''}
                                    ${isTriggerActive ? 'bg-spotify-green' : 'bg-spotify-lightgray/40'}`}
                                >
                                  <span
                                    className={`inline-block h-2.5 w-2.5 rounded-full bg-white transition-transform ${
                                      isTriggerActive ? 'translate-x-3' : 'translate-x-0.5'
                                    }`}
                                  />
                                  {isTriggerToggling && (
                                    <Loader2
                                      size={8}
                                      className="absolute inset-0 m-auto animate-spin text-white"
                                    />
                                  )}
                                </span>
                              </button>
                            )}
                            {connected ? (
                              <span className="inline-flex items-center gap-1 text-[10px] text-spotify-green font-medium">
                                <CheckCircle2 size={12} /> Connected
                              </span>
                            ) : (
                              <span className="text-[10px] text-spotify-lightgray">Not Connected</span>
                            )}
                          </div>
                        </div>
                        <div className="flex gap-1.5">
                          {connected ? (
                            <>
                              <button
                                type="button"
                                onClick={() => handleDisconnect(conn.source_tool)}
                                disabled={isLoading}
                                className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full text-[10px]
                                           text-spotify-silver border border-spotify-gray
                                           hover:text-spotify-red hover:border-spotify-red
                                           disabled:opacity-50 transition-colors"
                              >
                                {isLoading ? <Loader2 size={10} className="animate-spin" /> : <Unlink size={10} />}
                                Disconnect
                              </button>
                              <button
                                type="button"
                                onClick={() => handleConnect(conn)}
                                disabled={isLoading}
                                className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full text-[10px]
                                           text-spotify-silver border border-spotify-gray
                                           hover:text-spotify-white hover:border-spotify-white
                                           disabled:opacity-50 transition-colors"
                              >
                                <ExternalLink size={10} />
                                Re-auth
                              </button>
                            </>
                          ) : (
                            <button
                              type="button"
                              onClick={() => handleConnect(conn)}
                              disabled={isLoading}
                              className="inline-flex items-center gap-1 px-3 py-1 rounded-full text-[10px]
                                         font-medium text-white bg-spotify-green
                                         hover:bg-spotify-green-light disabled:opacity-50
                                         transition-colors"
                            >
                              {isLoading ? <Loader2 size={10} className="animate-spin" /> : <ExternalLink size={10} />}
                              Connect
                            </button>
                          )}
                        </div>
                      </div>
                    );
                  })}
                </div>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-sm text-left">
                    <thead>
                      <tr className="border-b border-spotify-gray text-spotify-lightgray text-[10px] uppercase tracking-wider">
                        <th className="py-2 pr-4">Account</th>
                        <th className="py-2 px-4">Auth</th>
                        <th className="py-2 px-4">Status</th>
                        <th className="py-2 px-4">Trigger</th>
                        <th className="py-2 pl-4 text-right">Actions</th>
                      </tr>
                    </thead>
                    <tbody>
                      {displayedConnections.map((conn) => {
                        const connected = isConnected(conn.source_tool);
                        const isLoading = actionLoading === conn.source_tool;
                        const triggerService = TRIGGER_ELIGIBLE_TOOLS[conn.source_tool];
                        const triggerStatus = triggerService
                          ? triggerStatusMap.get(triggerService)
                          : undefined;
                        const isTriggerEligible = !!triggerService;
                        const isTriggerActive = triggerStatus?.is_active ?? false;
                        const isTriggerToggling = triggerLoading === conn.source_tool;
                        return (
                          <tr
                            key={conn.source_tool}
                            className="border-b border-spotify-gray/50 hover:bg-spotify-gray/30 transition-colors"
                          >
                            <td className="py-2.5 pr-4 text-spotify-white font-medium text-xs">
                              <span className="flex items-center gap-2">
                                <BrandIcon name={conn.source_tool} size={14} className="shrink-0 opacity-80" />
                                {formatAccountName(conn.source_tool)}
                              </span>
                            </td>
                            <td className="py-2.5 px-4">
                              <span className="px-2 py-0.5 rounded-full text-[10px] bg-spotify-gray text-spotify-silver">
                                OAuth
                              </span>
                            </td>
                            <td className="py-2.5 px-4">
                              {connected ? (
                                <span className="inline-flex items-center gap-1 text-[10px] text-spotify-green font-medium">
                                  <CheckCircle2 size={12} /> Connected
                                </span>
                              ) : (
                                <span className="text-[10px] text-spotify-lightgray">
                                  Not Connected
                                </span>
                              )}
                            </td>
                            <td className="py-2.5 px-4">
                              {isTriggerEligible ? (
                                <button
                                  type="button"
                                  onClick={() => handleTriggerToggle(conn.source_tool)}
                                  disabled={!connected || isTriggerToggling}
                                  title={
                                    !connected
                                      ? 'Connect account first'
                                      : isTriggerActive
                                        ? 'Deactivate trigger'
                                        : 'Activate trigger'
                                  }
                                  className={`relative inline-flex h-4 w-7 shrink-0 items-center rounded-full transition-colors
                                    ${!connected ? 'opacity-30 cursor-not-allowed' : 'cursor-pointer'}
                                    ${isTriggerActive ? 'bg-spotify-green' : 'bg-spotify-lightgray/40'}`}
                                >
                                  <span
                                    className={`inline-block h-3 w-3 rounded-full bg-white transition-transform ${
                                      isTriggerActive ? 'translate-x-3.5' : 'translate-x-0.5'
                                    }`}
                                  />
                                  {isTriggerToggling && (
                                    <Loader2
                                      size={10}
                                      className="absolute inset-0 m-auto animate-spin text-white"
                                    />
                                  )}
                                </button>
                              ) : (
                                <span className="text-[10px] text-spotify-lightgray">--</span>
                              )}
                            </td>
                            <td className="py-2.5 pl-4 text-right">
                              <div className="flex items-center justify-end gap-1.5">
                                {connected ? (
                                  <>
                                    <button
                                      type="button"
                                      onClick={() =>
                                        handleDisconnect(conn.source_tool)
                                      }
                                      disabled={isLoading}
                                      className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full text-[10px]
                                                 text-spotify-silver border border-spotify-gray
                                                 hover:text-spotify-red hover:border-spotify-red
                                                 disabled:opacity-50 transition-colors"
                                    >
                                      {isLoading ? (
                                        <Loader2
                                          size={10}
                                          className="animate-spin"
                                        />
                                      ) : (
                                        <Unlink size={10} />
                                      )}
                                      Disconnect
                                    </button>
                                    <button
                                      type="button"
                                      onClick={() => handleConnect(conn)}
                                      disabled={isLoading}
                                      className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full text-[10px]
                                                 text-spotify-silver border border-spotify-gray
                                                 hover:text-spotify-white hover:border-spotify-white
                                                 disabled:opacity-50 transition-colors"
                                    >
                                      <ExternalLink size={10} />
                                      Re-authorize
                                    </button>
                                  </>
                                ) : (
                                  <button
                                    type="button"
                                    onClick={() => handleConnect(conn)}
                                    disabled={isLoading}
                                    className="inline-flex items-center gap-1 px-3 py-1 rounded-full text-[10px]
                                               font-medium text-white bg-spotify-green
                                               hover:bg-spotify-green-light disabled:opacity-50
                                               transition-colors"
                                  >
                                    {isLoading ? (
                                      <Loader2
                                        size={10}
                                        className="animate-spin"
                                      />
                                    ) : (
                                      <ExternalLink size={10} />
                                    )}
                                    Connect
                                  </button>
                                )}
                              </div>
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              )}
            </>
          )}
        </div>
      </div>
    </div>
  );
}
