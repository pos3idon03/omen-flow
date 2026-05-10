import type { IconType } from 'react-icons';
import {
  SiGmail,
  SiSlack,
  SiTelegram,
  SiGoogledrive,
  SiGooglesheets,
  SiGoogledocs,
  SiGoogleslides,
  SiGooglecalendar,
  SiGithub,
  SiGitlab,
  SiJira,
  SiAsana,
  SiNotion,
  SiConfluence,
  SiSalesforce,
  SiZendesk,
  SiMailchimp,
  SiMeta,
  SiInstagram,
  SiX,
  SiPersonio,
  SiSap,
  SiWhatsapp,
  SiGoogle,
  SiCanva,
  SiPython,
  SiTodoist,
  SiOpenai,
  SiAnthropic,
  SiMistralai,
  SiMermaid,
  SiOllama,
  SiPaypal,
  SiAtlassian,
  SiLinear,
  SiFigma,
  SiSquare,
} from 'react-icons/si';
import { FaChartLine, FaFilePdf, FaLinkedin, FaMicrosoft, FaShieldHalved } from 'react-icons/fa6';

const TOOL_ICONS: Record<string, IconType> = {
  nango_gmail_toolkit: SiGmail,
  nango_outlook_toolkit: FaMicrosoft,
  nango_slack_toolkit: SiSlack,
  nango_telegram_toolkit: SiTelegram,
  nango_google_drive_toolkit: SiGoogledrive,
  nango_google_sheets_toolkit: SiGooglesheets,
  nango_google_docs_toolkit: SiGoogledocs,
  nango_google_slides_toolkit: SiGoogleslides,
  nango_google_calendar_toolkit: SiGooglecalendar,
  nango_onedrive_toolkit: FaMicrosoft,
  nango_github_toolkit: SiGithub,
  nango_gitlab_toolkit: SiGitlab,
  nango_jira_toolkit: SiJira,
  nango_asana_toolkit: SiAsana,
  nango_notion_toolkit: SiNotion,
  nango_confluence_toolkit: SiConfluence,
  nango_salesforce_toolkit: SiSalesforce,
  nango_zendesk_toolkit: SiZendesk,
  nango_mailchimp_toolkit: SiMailchimp,
  nango_facebook_toolkit: SiMeta,
  nango_linkedin_toolkit: FaLinkedin,
  nango_linkedin_org_toolkit: FaLinkedin,
  nango_instagram_toolkit: SiInstagram,
  nango_twitter_toolkit: SiX,
  nango_personio_recruiting_toolkit: SiPersonio,
  nango_sap_s4hana_toolkit: SiSap,
  nango_whatsapp_toolkit: SiWhatsapp,
  google_search: SiGoogle,
  google_maps: SiGoogle,
  canva_toolkit: SiCanva,
  excel_toolkit: FaMicrosoft,
  word_toolkit: FaMicrosoft,
  powerpoint_toolkit: FaMicrosoft,
  pdf_toolkit: FaFilePdf,
  code_execution: SiPython,
  todoist_toolkit: SiTodoist,
  mermaid_chart_toolkit: SiMermaid,
  nango_paypal_toolkit: SiPaypal,
  nango_atlassian_toolkit: SiAtlassian,
  nango_linear_toolkit: SiLinear,
  nango_figma_toolkit: SiFigma,
  nango_square_toolkit: SiSquare,
  semgrep_toolkit: FaShieldHalved,
  yahoo_finance_toolkit: FaChartLine,
};

const VENDOR_ICONS: Record<string, IconType> = {
  openai: SiOpenai,
  anthropic: SiAnthropic,
  google: SiGoogle,
  vertex_ai: SiGoogle,
  mistral: SiMistralai,
  ollama: SiOllama,
};

interface BrandIconProps {
  name?: string;
  vendor?: string;
  size?: number;
  className?: string;
}

export default function BrandIcon({ name, vendor, size = 16, className }: BrandIconProps) {
  const Icon =
    (name ? TOOL_ICONS[name.toLowerCase()] : undefined) ??
    (vendor ? VENDOR_ICONS[vendor.toLowerCase()] : undefined);

  if (!Icon) return null;

  return <Icon size={size} className={className} />;
}
