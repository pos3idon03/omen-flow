export type TransportType = 'http' | 'grpc';
export type ToolType = 'mcp' | 'langchain' | 'library';
export type AuthMethod = 'none' | 'bearer' | 'api_key_query';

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
      'google_search', 'google_maps', 'url_context', 'searxng_search', 'searxng_news_search',
      'searxng_academic_search', 'searxng_image_search', 'searxng_discussion_search',
    ],
  },
  { key: 'coding', label: 'Coding', tools: ['code_execution', 'sandbox_toolkit'] },
  { key: 'design', label: 'Design', tools: ['drawio_toolkit'] },
  {
    key: 'office',
    label: 'Office',
    tools: [
      'excel_toolkit', 'word_toolkit', 'powerpoint_toolkit', 'pdf_toolkit', 'markitdown_toolkit',
      'file_download_toolkit',
    ],
  },
];

export const ALL_CATEGORIZED_TOOLS = new Set(TOOL_CATEGORIES.flatMap((c) => c.tools));

/** Gemini tools that run at Google. Nothing there can wait for a reviewer. */
export const LIBRARY_SOURCES: ReadonlySet<string> = new Set([
  'google_search', 'google_maps', 'url_context', 'code_execution',
]);

/** Whether the tool has what it needs to run. Only custom servers need a key. */
export function isToolAuthorized(tool: ToolResponse): boolean {
  return tool.is_builtin || tool.auth_method === 'none' || tool.has_api_key;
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
