import { isStdioCommand } from '../types/tool';
import type { AuthMethod, StdioCommand, ToolResponse, TransportType } from '../types/tool';
import { asAddress } from './savedKey';

/** A header or an environment variable in the form. The value of a saved one is not known here: empty means unchanged. */
export interface NameValueRow {
  id: number;
  name: string;
  value: string;
  saved: boolean;
}

/** The connection of a custom tool in the form. The fields of the type that is not chosen stay, but are not sent. */
export interface Connection {
  transport: TransportType;
  url: string;
  headers: NameValueRow[];
  /** A saved one that is not supported stays as it is, until the person chooses another. */
  command: string;
  /** One argument per line. */
  args: string;
  env: NameValueRow[];
}

export interface ConnectionProblem {
  text: string;
  /** Where it is: a row, or a field of the connection. */
  at: number | 'url' | 'command' | 'args';
}

let lastId = 0;
export const newRow = (name = '', value = '', saved = false): NameValueRow => ({ id: ++lastId, name, value, saved });
export const rowsOf = (values: Record<string, string>) => Object.entries(values).map(([name, value]) => newRow(name, value));

export function savedConnection(tool: ToolResponse | null): Connection {
  return {
    transport: tool?.transport ?? 'http',
    url: tool?.url ?? '',
    headers: (tool?.header_names ?? []).map((name) => newRow(name, '', true)),
    command: tool?.transport === 'stdio' ? tool.command ?? '' : 'uvx',
    args: (tool?.args ?? []).join('\n'),
    env: (tool?.env_names ?? []).map((name) => newRow(name, '', true)),
  };
}

const argList = (args: string) => args.split('\n').map((arg) => arg.trim()).filter(Boolean);
const sentRows = (c: Connection) => (c.transport === 'stdio' ? c.env : c.headers);

/** What the tool connects to, in one line: its address, or its command line. */
export const connectionText = (tool: ToolResponse) =>
  tool.transport === 'stdio' ? [tool.command, ...(tool.args ?? [])].join(' ') : tool.url ?? '';

/**
 * Why saved values have to be entered again, or '' when they are kept. Like the key, they go only where they were
 * typed for. A variable can lead a command somewhere else too, so a new value of one counts. The server has the same rule.
 */
export function enterAgainReason(c: Connection, tool: ToolResponse): string {
  const rows = sentRows(c);
  if (!rows.some((row) => row.saved && !row.value)) return '';
  const targetChanged = c.transport === 'stdio'
    ? c.command !== tool.command || argList(c.args).join('\n') !== (tool.args ?? []).join('\n')
    : asAddress(c.url) !== asAddress(tool.url);
  if (targetChanged) {
    return `The saved values belong to ${connectionText(tool)}, so they are not sent to anything else. Enter each value again, or remove its row.`;
  }
  // A new row counts once something is typed in it.
  if (c.transport === 'stdio' && rows.some((row) => row.value || (!row.saved && row.name.trim()))) {
    return 'Environment variables changed, so the saved values must be entered again. This keeps them from being sent somewhere else. Enter each value again, or remove its row.';
  }
  return '';
}

/** What an update says about the API key. Without a word about it the server keeps the saved one, an empty one removes it. */
export function apiKeyFields(
  c: Connection, authMethod: AuthMethod, apiKey: string, keyStaysBehind: boolean,
): { api_key?: string } {
  // The server removes the key of a tool that now runs a command.
  if (c.transport === 'stdio') return {};
  if (authMethod === 'none') return keyStaysBehind ? { api_key: '' } : {};
  return apiKey ? { api_key: apiKey } : {};
}

function rowsChanged(rows: NameValueRow[], savedNames: string[] = []): boolean {
  return rows.length !== savedNames.length || rows.some((row) => !row.saved || !!row.value);
}

export function connectionChanged(c: Connection, tool: ToolResponse | null): boolean {
  const saved = savedConnection(tool);
  return c.transport !== saved.transport || c.url !== saved.url || c.command !== saved.command || c.args !== saved.args
    || rowsChanged(c.env, tool?.env_names) || rowsChanged(c.headers, tool?.header_names);
}

/** What the server would refuse, or what would fail later. */
export function connectionProblem(c: Connection, authMethod: AuthMethod): ConnectionProblem | null {
  const isStdio = c.transport === 'stdio';
  if (isStdio && !isStdioCommand(c.command)) {
    return { at: 'command', text: 'Choose a command. The saved one is not supported.' };
  }
  if (isStdio && argList(c.args).length === 0) {
    return { at: 'args', text: 'Enter at least one argument: the name of the package to run.' };
  }
  if (!isStdio && !c.url.trim()) return { at: 'url', text: 'Enter the MCP Server URL.' };

  const noun = isStdio ? 'environment variable' : 'header';
  const seen = new Set<string>();
  for (const row of sentRows(c)) {
    const name = row.name.trim();
    // Header names are the same in any case, names of environment variables are not.
    const key = isStdio ? name : name.toLowerCase();
    if (!name) return { at: row.id, text: `Enter a name for each ${noun}, or remove the empty row.` };
    if (seen.has(key)) return { at: row.id, text: `There are two rows for the ${noun} ${name}. Remove one.` };
    if (!row.saved && !row.value) return { at: row.id, text: `Enter a value for ${name}, or remove the row.` };
    if (key === 'authorization' && !isStdio && (authMethod === 'bearer' || authMethod === 'oauth')) {
      const token = authMethod === 'oauth' ? 'OAuth' : 'bearer';
      return { at: row.id, text: `The ${token} token is sent as the Authorization header. Remove that row, or choose the auth method None.` };
    }
    seen.add(key);
  }
  return null;
}

/** The fields for the server: only those of the chosen type, and the saved values only when something changed in them. */
export function connectionFields(c: Connection, tool: ToolResponse | null) {
  const rows = sentRows(c);
  const isStdio = c.transport === 'stdio';
  const changed = rowsChanged(rows, isStdio ? tool?.env_names : tool?.header_names);
  // Null keeps a saved value. Only an update has saved rows, so a new tool never sends it.
  const values = Object.fromEntries(rows.map((row) => [row.name.trim(), row.saved && !row.value ? null : row.value])) as Record<string, string>;
  return isStdio
    ? { transport: c.transport, command: c.command as StdioCommand, args: argList(c.args), ...(changed ? { env: values } : {}) }
    : { transport: c.transport, url: c.url.trim(), ...(changed ? { headers: values } : {}) };
}
