import { useState, useEffect } from 'react';
import { useUIStore } from '../stores/uiStore';
import SettingsSidebar, { MobileSettingsTabs, type SettingsSection } from '../components/settings/SettingsSidebar';
import ProfileSection from '../components/settings/ProfileSection';
import ConnectedAccounts from '../components/settings/ConnectedAccounts';
import ChangePasswordForm from '../components/settings/ChangePasswordForm';
import TwoFactorSection from '../components/settings/TwoFactorSection';

const SECTION_TITLES: Record<SettingsSection, string> = {
  profile: 'Profile',
  accounts: 'Connected Accounts',
  password: 'Change Password',
  '2fa': 'Two-Factor Authentication',
};

const SECTION_DESCRIPTIONS: Record<SettingsSection, string> = {
  profile: 'Change your display name, choose an avatar, or upload a photo',
  accounts: 'Manage your OAuth connections for workflow tools',
  password: 'Update your account password',
  '2fa': 'Secure your account with an authenticator app',
};

function useOAuthReturnHandler() {
  const addToast = useUIStore((s) => s.addToast);

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const checks: [string, string][] = [
      ['gmail_auth', 'Gmail'],
      ['gcal_auth', 'Google Calendar'],
      ['o365_auth', 'Microsoft 365'],
      ['github_auth', 'GitHub'],
    ];
    for (const [param, label] of checks) {
      const val = params.get(param);
      if (val === 'success') {
        addToast(`${label} connected successfully`, 'success');
      } else if (val === 'error') {
        addToast(`${label} authorization failed`, 'error');
      }
    }
    if ([...params.keys()].some((k) => k.endsWith('_auth'))) {
      const url = new URL(window.location.href);
      checks.forEach(([p]) => url.searchParams.delete(p));
      window.history.replaceState({}, '', url.pathname);
    }
  }, [addToast]);
}

function SectionContent({ section }: { section: SettingsSection }) {
  switch (section) {
    case 'profile':
      return <ProfileSection />;
    case 'accounts':
      return <ConnectedAccounts />;
    case 'password':
      return <ChangePasswordForm />;
    case '2fa':
      return <TwoFactorSection />;
  }
}

export default function SettingsPage() {
  const [activeSection, setActiveSection] = useState<SettingsSection>('profile');
  const [collapsed, setCollapsed] = useState(false);
  const isMobile = useUIStore((s) => s.isMobile);
  useOAuthReturnHandler();

  return (
    <div className="h-full flex flex-col md:flex-row overflow-hidden">
      <SettingsSidebar
        activeSection={activeSection}
        onSelect={setActiveSection}
        collapsed={collapsed}
        onToggleCollapse={() => setCollapsed((c) => !c)}
      />

      {isMobile && (
        <MobileSettingsTabs activeSection={activeSection} onSelect={setActiveSection} />
      )}

      <main className="flex-1 flex flex-col overflow-hidden">
        <div className="shrink-0 px-4 md:px-6 pt-4 md:pt-6 pb-3 md:pb-4">
          <h1 className="text-lg md:text-xl font-bold text-spotify-white mb-1">
            {SECTION_TITLES[activeSection]}
          </h1>
          <p className="text-xs md:text-sm text-spotify-lightgray">
            {SECTION_DESCRIPTIONS[activeSection]}
          </p>
        </div>
        <div className={`flex-1 overflow-y-auto px-4 md:px-6 pb-6 ${
          activeSection === 'accounts' ? '' : 'max-w-2xl'
        }`}>
          <SectionContent section={activeSection} />
        </div>
      </main>
    </div>
  );
}
