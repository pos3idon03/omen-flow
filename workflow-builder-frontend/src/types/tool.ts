export type TransportType = 'http' | 'sse' | 'stdio';
/** What can start a stdio server. */
export const STDIO_COMMANDS = [
  { value: 'uvx', label: 'uvx (Python packages)' },
  { value: 'npx', label: 'npx (Node packages)' },
] as const;
export type StdioCommand = (typeof STDIO_COMMANDS)[number]['value'];
export const isStdioCommand = (command: string): command is StdioCommand => STDIO_COMMANDS.some((c) => c.value === command);
export type ToolType = 'mcp' | 'langchain';
/** `composio` is a connected app: only an admin changes it, under Connected apps. */
export type AuthMethod = 'none' | 'bearer' | 'api_key_query' | 'oauth' | 'composio';

export interface ToolResponse {
  id: string;
  name: string;
  description: string;
  instructions: string;
  source_tool: string;
  url: string;
  transport: TransportType;
  has_api_key: boolean;
  tool_type: ToolType;
  is_builtin: boolean;
  auth_method: AuthMethod;
  /** Whether the plan of a deep agent may give this tool to a step. Missing counts as off. */
  deep_agents?: boolean;
  /** What starts a stdio server. */
  command?: string | null;
  args?: string[];
  /** Saved environment variables and headers. Their values are never sent here. */
  env_names?: string[];
  header_names?: string[];
  /** OAuth. The secret is never sent here, and oauth_connected is about the person who is signed in. */
  oauth_client_id?: string;
  has_oauth_client_secret?: boolean;
  oauth_scopes?: string;
  oauth_connected?: boolean;
}

export interface CreateToolRequest {
  name: string;
  description: string;
  instructions?: string;
  source_tool?: string;
  url?: string;
  api_key?: string;
  transport?: TransportType;
  tool_type?: ToolType;
  auth_method?: AuthMethod;
  deep_agents?: boolean;
  command?: StdioCommand;
  args?: string[];
  env?: Record<string, string>;
  headers?: Record<string, string>;
  oauth_client_id?: string;
  oauth_client_secret?: string;
  oauth_scopes?: string;
}

export interface UpdateToolRequest {
  name?: string;
  description?: string;
  instructions?: string;
  source_tool?: string;
  url?: string;
  api_key?: string;
  transport?: TransportType;
  tool_type?: ToolType;
  auth_method?: AuthMethod;
  deep_agents?: boolean;
  command?: StdioCommand;
  args?: string[];
  /** The full set. Null keeps the saved value of that name, and without the field all are kept. */
  env?: Record<string, string | null>;
  headers?: Record<string, string | null>;
  oauth_client_id?: string;
  /** Write-only. Empty removes the saved one. */
  oauth_client_secret?: string;
  oauth_scopes?: string;
  change_summary?: string;
}

export interface ToolListResponse {
  tools: ToolResponse[];
  total: number;
}

export interface TestToolRequest {
  api_key?: string;
}

export interface TestToolResponse {
  success: boolean;
  message: string;
  details: Record<string, unknown> & {
    tools?: Array<{ name: string; description: string }>;
  };
}

export interface McpToolInfo {
  name: string;
  description: string;
}

export interface ListMcpToolsResponse {
  tools: McpToolInfo[];
}

export interface ToolSchemaResponse {
  tool_name: string;
  input_schema: Record<string, unknown>;
  description: string;
}

export interface InvokeMcpToolRequest {
  tool_name: string;
  input_data: Record<string, unknown>;
}

export interface InvokeMcpToolResponse {
  success: boolean;
  result: unknown;
  error: string | null;
}

export interface ToolCategory {
  key: string;
  label: string;
  tools: string[];
}

export const TOOL_CATEGORIES: ToolCategory[] = [
  {
    key: 'search',
    label: 'Search',
    tools: [
      'crawl4ai', 'searxng_search', 'searxng_news_search',
      'searxng_academic_search', 'searxng_image_search', 'searxng_discussion_search',
      'google_maps_toolkit',
    ],
  },
  { key: 'coding', label: 'Coding', tools: ['sandbox_toolkit'] },
  { key: 'design', label: 'Design', tools: ['drawio_toolkit'] },
  {
    key: 'office',
    label: 'Office',
    tools: [
      'excel_toolkit', 'word_toolkit', 'powerpoint_toolkit', 'pdf_toolkit', 'markitdown_toolkit',
      'file_download_toolkit',
    ],
  },
  { key: 'finance', label: 'Finance', tools: ['yahoo_finance_toolkit'] },
];

export const ALL_CATEGORIZED_TOOLS = new Set(TOOL_CATEGORIES.flatMap((c) => c.tools));

export const isConnectedApp = (tool: ToolResponse): boolean => tool.auth_method === 'composio';

/** The sections after those of the built-in tools, without empty ones. */
export function otherSections(tools: ToolResponse[]): { key: string; label: string; tools: ToolResponse[] }[] {
  const others = tools.filter((t) => !ALL_CATEGORIZED_TOOLS.has(t.source_tool?.toLowerCase() ?? ''));
  return [
    { key: 'apps', label: 'Connected apps', tools: others.filter(isConnectedApp) },
    { key: 'custom', label: 'Custom', tools: others.filter((t) => !isConnectedApp(t)) },
  ].filter((section) => section.tools.length > 0);
}

/** The built-in Google Maps tool, the only built-in tool that needs a key. */
export function isGoogleMaps(tool: ToolResponse): boolean {
  return tool.is_builtin && tool.source_tool === 'google_maps_toolkit';
}

/** Whether the tool has what it needs to run. Each person connects their own account to an OAuth tool. */
export function isToolAuthorized(tool: ToolResponse): boolean {
  if (isGoogleMaps(tool)) return tool.has_api_key;
  return tool.is_builtin || tool.transport === 'stdio' || tool.auth_method === 'none' || tool.auth_method === 'oauth'
    || isConnectedApp(tool)
    || tool.has_api_key;
}

export interface OAuthRedirectUris {
  builder: string;
  chat: string;
}

export interface PrettifyRequest {
  raw_text: string;
  tools_info: McpToolInfo[];
}

export interface PrettifyResponse {
  formatted_text: string;
}

export interface PlaygroundStep {
  tool_name: string;
  tool_args: Record<string, unknown>;
  result: unknown;
  success: boolean;
  error: string | null;
}

export interface PlaygroundResponse {
  plan: string;
  thinking: string;
  steps: PlaygroundStep[];
  final_answer: string;
  success: boolean;
  error: string | null;
}
