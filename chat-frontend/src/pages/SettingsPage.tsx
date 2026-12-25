import { useEffect, useState } from 'react';
import { useLocation } from 'react-router-dom';
import { useUIStore } from '../stores/uiStore';
import SettingsSidebar, { MobileSettingsTabs, type SettingsSection } from '../components/settings/SettingsSidebar';
import ThemeToggle from '../components/shared/ThemeToggle';
import ProfileSection from '../components/settings/ProfileSection';
import ConnectedAccounts from '../components/settings/ConnectedAccounts';
import AppAccounts from '../components/settings/AppAccounts';
import ToolAccounts from '../components/settings/ToolAccounts';
import ChangePasswordForm from '../components/settings/ChangePasswordForm';
import TwoFactorSection from '../components/settings/TwoFactorSection';

const SECTION_TITLES: Record<SettingsSection, string> = {
  profile: 'Profile',
  appearance: 'Appearance',
  accounts: 'Connected Accounts',
  password: 'Change Password',
  '2fa': 'Two-Factor Authentication',
};

const SECTION_DESCRIPTIONS: Record<SettingsSection, string> = {
  profile: 'Change your display name, choose an avatar, or upload a photo',
  appearance: 'Choose a light or a dark page. System follows the setting of your device',
  accounts: 'Connect your accounts for tools, and write to your workflows from Telegram or Slack through a bot of your own',
  password: 'Update your account password',
  '2fa': 'Secure your account with an authenticator app',
};

function SectionContent({ section }: { section: SettingsSection }) {
  switch (section) {
    case 'profile':
      return <ProfileSection />;
    case 'appearance':
      return <ThemeToggle />;
    case 'accounts':
      return (
        <div className="space-y-8">
          <AppAccounts />
          <ToolAccounts />
          <ConnectedAccounts />
        </div>
      );
    case 'password':
      return <ChangePasswordForm />;
    case '2fa':
      return <TwoFactorSection />;
  }
}

export default function SettingsPage() {
  const { state } = useLocation();
  const asked: SettingsSection | undefined = state?.section;
  const [activeSection, setActiveSection] = useState<SettingsSection>(asked ?? 'profile');
  // A link to one section can be pressed while another is open here.
  useEffect(() => {
    if (asked) setActiveSection(asked);
  }, [asked, state]);
  const [collapsed, setCollapsed] = useState(false);
  const isMobile = useUIStore((s) => s.isMobile);

  return (
    <div className={`h-full flex ${isMobile ? 'flex-col' : 'flex-row'} overflow-hidden`}>
      <SettingsSidebar
        activeSection={activeSection}
        onSelect={setActiveSection}
        collapsed={collapsed}
        onToggleCollapse={() => setCollapsed((c) => !c)}
      />

      {isMobile && (
        <MobileSettingsTabs activeSection={activeSection} onSelect={setActiveSection} />
      )}

      <main className="flex-1 min-w-0 flex flex-col overflow-hidden">
        <div className="shrink-0 px-4 md:px-6 pt-4 md:pt-6 pb-3 md:pb-4">
          <h1 className="text-lg md:text-xl font-semibold text-ink mb-1">
            {SECTION_TITLES[activeSection]}
          </h1>
          <p className="text-xs md:text-sm text-ink-subtle">
            {SECTION_DESCRIPTIONS[activeSection]}
          </p>
        </div>
        <div className="flex-1 overflow-y-auto px-4 md:px-6 pb-6 max-w-2xl">
          <SectionContent section={activeSection} />
        </div>
      </main>
    </div>
  );
}
