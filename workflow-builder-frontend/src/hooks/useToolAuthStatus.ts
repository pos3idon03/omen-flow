import { useState, useEffect, useCallback } from 'react';
import { nangoAuthStatus } from '../api/tools';
import { NANGO_SOURCE_TOOLS } from '../types/tool';
import type { ToolResponse } from '../types/tool';

function isNangoSource(tool: ToolResponse): boolean {
  return tool.source_tool in NANGO_SOURCE_TOOLS;
}

function isLibraryTool(tool: ToolResponse): boolean {
  return tool.tool_type === 'library';
}

export interface UseToolAuthStatusReturn {
  nangoStatuses: Map<string, boolean>;
  isToolAuthorized: (tool: ToolResponse) => boolean;
  refreshStatuses: () => void;
}

export function useToolAuthStatus(): UseToolAuthStatusReturn {
  const [nangoStatuses, setNangoStatuses] = useState<Map<string, boolean>>(new Map());

  const loadStatuses = useCallback(() => {
    nangoAuthStatus()
      .then((items) => {
        const map = new Map<string, boolean>();
        for (const item of items) map.set(item.source_tool, item.connected);
        setNangoStatuses(map);
      })
      .catch(() => {});
  }, []);

  useEffect(() => {
    loadStatuses();
  }, [loadStatuses]);

  const isToolAuthorized = useCallback(
    (tool: ToolResponse): boolean => {
      if (tool.auth_method === 'none' && !isNangoSource(tool)) return true;
      if (isLibraryTool(tool)) return true;
      if (isNangoSource(tool)) return nangoStatuses.get(tool.source_tool) ?? false;
      return tool.has_api_key;
    },
    [nangoStatuses],
  );

  return { nangoStatuses, isToolAuthorized, refreshStatuses: loadStatuses };
}
