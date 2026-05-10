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
  { key: 'email', label: 'Email', tools: ['nango_gmail_toolkit', 'nango_outlook_toolkit'] },
  { key: 'messaging', label: 'Messaging', tools: ['nango_whatsapp_toolkit', 'nango_slack_toolkit', 'nango_telegram_toolkit'] },
  { key: 'storage', label: 'Storage', tools: ['nango_google_drive_toolkit', 'nango_google_sheets_toolkit', 'nango_google_docs_toolkit', 'nango_google_slides_toolkit', 'nango_onedrive_toolkit'] },
  { key: 'search', label: 'Search', tools: ['google_search', 'google_maps', 'tavily_search', 'firecrawl_toolkit', 'url_context', 'searxng_search'] },
  { key: 'scheduling', label: 'Scheduling', tools: ['nango_google_calendar_toolkit'] },
  { key: 'finance', label: 'Finance', tools: ['alphavantage', 'yahoo_finance_toolkit', 'nango_paypal_toolkit', 'nango_square_toolkit'] },
  { key: 'accounting', label: 'Accounting', tools: ['mydata_toolkit'] },
  { key: 'erp', label: 'ERP', tools: ['nango_sap_s4hana_toolkit'] },
  { key: 'coding', label: 'Coding', tools: ['nango_github_toolkit', 'nango_gitlab_toolkit', 'code_execution', 'sandbox_toolkit', 'semgrep_toolkit'] },
  { key: 'collaboration', label: 'Collaboration', tools: ['nango_jira_toolkit', 'todoist_toolkit', 'nango_asana_toolkit', 'nango_notion_toolkit', 'nango_confluence_toolkit', 'nango_atlassian_toolkit', 'nango_linear_toolkit'] },
  { key: 'customer_support', label: 'Customer Support', tools: ['nango_salesforce_toolkit', 'nango_zendesk_toolkit'] },
  { key: 'design', label: 'Design', tools: ['canva_toolkit', 'mermaid_chart_toolkit', 'drawio_toolkit', 'nango_figma_toolkit'] },
  { key: 'office', label: 'Office', tools: ['excel_toolkit', 'word_toolkit', 'powerpoint_toolkit', 'pdf_toolkit', 'slidespeak_toolkit', 'alai_toolkit', 'markitdown_toolkit'] },
  { key: 'marketing', label: 'Marketing', tools: ['nango_mailchimp_toolkit'] },
  { key: 'operations', label: 'Operations', tools: ['playwright_toolkit', 'skyvern_toolkit'] },
  { key: 'social', label: 'Social', tools: ['nango_facebook_toolkit', 'nango_linkedin_toolkit', 'nango_linkedin_org_toolkit', 'nango_instagram_toolkit', 'nango_twitter_toolkit'] },
  { key: 'hr', label: 'HR', tools: ['nango_personio_recruiting_toolkit'] },
  { key: 'other', label: 'Other', tools: ['openweathermap'] },
];

export const ALL_CATEGORIZED_TOOLS = new Set(TOOL_CATEGORIES.flatMap((c) => c.tools));

export interface NangoAuthStartResponse {
  session_token: string;
}

export interface NangoAuthVerifyResponse {
  connected: boolean;
  connection_id?: string;
  source_tool?: string;
  message?: string;
}

export interface NangoSaveConnectionResponse {
  connected: boolean;
  connection_id: string;
}

export interface NangoAuthStatusItem {
  source_tool: string;
  integration_id: string;
  connected: boolean;
  connected_at: string | null;
}

export const NANGO_SOURCE_TOOLS: Record<string, string> = {
  nango_gmail_toolkit: 'google-mail',
  nango_google_calendar_toolkit: 'google-calendar',
  nango_google_drive_toolkit: 'google-drive',
  nango_google_sheets_toolkit: 'google-drive',
  nango_google_docs_toolkit: 'google-drive',
  nango_google_slides_toolkit: 'google-drive',
  nango_github_toolkit: 'github',
  nango_outlook_toolkit: 'outlook',
  nango_linkedin_toolkit: 'linkedin',
  nango_asana_toolkit: 'asana-mcp',
  nango_telegram_toolkit: 'telegram',
  nango_salesforce_toolkit: 'salesforce',
  nango_instagram_toolkit: 'instagram',
  nango_zendesk_toolkit: 'zendesk',
  nango_facebook_toolkit: 'facebook',
  nango_jira_toolkit: 'jira',
  nango_notion_toolkit: 'notion-mcp',
  nango_confluence_toolkit: 'confluence-lzjj',
  nango_whatsapp_toolkit: 'whatsapp-business',
  nango_twitter_toolkit: 'twitter-v2',
  nango_gitlab_toolkit: 'gitlab',
  nango_onedrive_toolkit: 'one-drive-personal',
  nango_slack_toolkit: 'slack-mcp',
  nango_personio_recruiting_toolkit: 'personio-recruiting',
  nango_sap_s4hana_toolkit: 'sap-odata-basic',
  nango_mailchimp_toolkit: 'mailchimp',
  nango_linkedin_org_toolkit: 'linkedin-org',
  canva_toolkit: 'canva',
  nango_atlassian_toolkit: 'atlassian-mcp',
  nango_linear_toolkit: 'linear',
  nango_figma_toolkit: 'figma',
  nango_paypal_toolkit: 'paypal',
  nango_square_toolkit: 'square',
};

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
