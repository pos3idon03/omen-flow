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
} from 'react-icons/si';
import { FaLinkedin, FaMicrosoft } from 'react-icons/fa6';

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
};

interface BrandIconProps {
  name?: string;
  size?: number;
  className?: string;
}

export default function BrandIcon({ name, size = 16, className }: BrandIconProps) {
  if (!name) return null;
  const Icon = TOOL_ICONS[name.toLowerCase()];
  if (!Icon) return null;
  return <Icon size={size} className={className} />;
}
