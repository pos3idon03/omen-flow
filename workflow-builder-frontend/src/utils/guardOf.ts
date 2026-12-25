import type { SkillApprovalConfig } from '../types/node';
import { isConnectedApp, type ToolResponse } from '../types/tool';

/** The approval settings of a tool. A connected app asks in the chat until somebody chooses something else. */
export function guardOf(tool: ToolResponse | undefined, saved: Record<string, SkillApprovalConfig>, id = tool?.id): SkillApprovalConfig {
  return (id && saved[id])
    || (tool && isConnectedApp(tool) ? { enabled: true, notification_channel: 'chat' } : { enabled: false });
}
