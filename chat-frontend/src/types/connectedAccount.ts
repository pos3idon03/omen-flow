export interface AccountCategory {
  key: string;
  label: string;
  tools: string[];
}

export const ACCOUNT_CATEGORIES: AccountCategory[] = [
  { key: 'email', label: 'Email', tools: ['nango_gmail_toolkit', 'nango_outlook_toolkit'] },
  { key: 'messaging', label: 'Messaging', tools: ['nango_whatsapp_toolkit', 'nango_slack_toolkit', 'nango_telegram_toolkit'] },
  { key: 'storage', label: 'Storage', tools: ['nango_google_drive_toolkit', 'nango_google_sheets_toolkit', 'nango_google_docs_toolkit', 'nango_google_slides_toolkit', 'nango_onedrive_toolkit'] },
  { key: 'scheduling', label: 'Scheduling', tools: ['nango_google_calendar_toolkit'] },
  { key: 'erp', label: 'ERP', tools: ['nango_sap_s4hana_toolkit'] },
  { key: 'coding', label: 'Coding', tools: ['nango_github_toolkit', 'nango_gitlab_toolkit'] },
  { key: 'collaboration', label: 'Collaboration', tools: ['nango_jira_toolkit', 'nango_asana_toolkit', 'nango_notion_toolkit', 'nango_confluence_toolkit'] },
  { key: 'customer_support', label: 'Customer Support', tools: ['nango_salesforce_toolkit', 'nango_zendesk_toolkit'] },
  { key: 'marketing', label: 'Marketing', tools: ['nango_mailchimp_toolkit'] },
  { key: 'social', label: 'Social', tools: ['nango_facebook_toolkit', 'nango_linkedin_toolkit', 'nango_linkedin_org_toolkit', 'nango_instagram_toolkit', 'nango_twitter_toolkit'] },
  { key: 'hr', label: 'HR', tools: ['nango_personio_recruiting_toolkit'] },
];

export const ALL_CATEGORIZED_TOOLS = new Set(
  ACCOUNT_CATEGORIES.flatMap((c) => c.tools),
);

export const DISPLAY_NAMES: Record<string, string> = {
  nango_gmail_toolkit: 'Gmail',
  nango_outlook_toolkit: 'Outlook',
  nango_whatsapp_toolkit: 'WhatsApp',
  nango_slack_toolkit: 'Slack',
  nango_telegram_toolkit: 'Telegram',
  nango_google_drive_toolkit: 'Google Drive',
  nango_google_sheets_toolkit: 'Google Sheets',
  nango_google_docs_toolkit: 'Google Docs',
  nango_google_slides_toolkit: 'Google Slides',
  nango_onedrive_toolkit: 'OneDrive',
  nango_google_calendar_toolkit: 'Google Calendar',
  nango_sap_s4hana_toolkit: 'SAP S/4HANA Cloud',
  nango_github_toolkit: 'GitHub',
  nango_gitlab_toolkit: 'GitLab',
  nango_jira_toolkit: 'Jira',
  nango_asana_toolkit: 'Asana',
  nango_notion_toolkit: 'Notion',
  nango_confluence_toolkit: 'Confluence',
  nango_salesforce_toolkit: 'Salesforce CRM',
  nango_zendesk_toolkit: 'Zendesk',
  nango_mailchimp_toolkit: 'Mailchimp',
  nango_facebook_toolkit: 'Meta Ads',
  nango_linkedin_toolkit: 'LinkedIn',
  nango_linkedin_org_toolkit: 'LinkedIn Org',
  nango_instagram_toolkit: 'Instagram',
  nango_twitter_toolkit: 'Twitter / X',
  nango_personio_recruiting_toolkit: 'Personio Recruiting',
};

export const TRIGGER_ELIGIBLE_TOOLS: Record<string, string> = {
  nango_gmail_toolkit: 'gmail',
  nango_outlook_toolkit: 'outlook',
  nango_telegram_toolkit: 'telegram',
  nango_whatsapp_toolkit: 'whatsapp',
  nango_google_calendar_toolkit: 'google_calendar',
};

export function formatAccountName(sourceTool: string): string {
  return (
    DISPLAY_NAMES[sourceTool] ??
    sourceTool.replace(/_/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase())
  );
}
