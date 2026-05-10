import { describe, it, expect } from 'vitest';
import { render } from '@testing-library/react';
import BrandIcon from '../components/shared/BrandIcon';

describe('BrandIcon', () => {
  it('renders an icon for a known tool name', () => {
    const { container } = render(<BrandIcon name="nango_gmail_toolkit" />);
    const svg = container.querySelector('svg');
    expect(svg).toBeTruthy();
  });

  it('returns null for an unknown tool name', () => {
    const { container } = render(<BrandIcon name="unknown_toolkit" />);
    expect(container.innerHTML).toBe('');
  });

  it('returns null when no name is provided', () => {
    const { container } = render(<BrandIcon />);
    expect(container.innerHTML).toBe('');
  });

  it('applies custom size and className', () => {
    const { container } = render(
      <BrandIcon name="nango_slack_toolkit" size={24} className="text-red-500" />,
    );
    const svg = container.querySelector('svg');
    expect(svg).toBeTruthy();
    expect(svg!.getAttribute('class')).toContain('text-red-500');
  });

  it('renders icons for all connected account integrations', () => {
    const tools = [
      'nango_gmail_toolkit',
      'nango_outlook_toolkit',
      'nango_slack_toolkit',
      'nango_telegram_toolkit',
      'nango_google_drive_toolkit',
      'nango_onedrive_toolkit',
      'nango_github_toolkit',
      'nango_gitlab_toolkit',
      'nango_linkedin_toolkit',
      'nango_instagram_toolkit',
      'nango_twitter_toolkit',
      'nango_salesforce_toolkit',
      'nango_zendesk_toolkit',
      'nango_notion_toolkit',
      'nango_confluence_toolkit',
      'nango_asana_toolkit',
      'nango_whatsapp_toolkit',
      'nango_mailchimp_toolkit',
      'nango_sap_s4hana_toolkit',
      'nango_personio_recruiting_toolkit',
    ];
    tools.forEach((tool) => {
      const { container, unmount } = render(<BrandIcon name={tool} />);
      expect(container.querySelector('svg')).toBeTruthy();
      unmount();
    });
  });
});
