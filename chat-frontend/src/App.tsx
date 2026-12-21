import { useEffect } from 'react';
import { BrowserRouter, Routes, Route } from 'react-router-dom';
import AuthGuard from './components/auth/AuthGuard';
import AppLayout from './components/layout/AppLayout';
import SignInPage from './pages/SignInPage';
import SignUpPage from './pages/SignUpPage';
import ForgotPasswordPage from './pages/ForgotPasswordPage';
import ResetPasswordPage from './pages/ResetPasswordPage';
import HomePage from './pages/HomePage';
import ThreadsPage from './pages/ThreadsPage';
import PositionChatPage from './pages/PositionChatPage';
import ApprovalsPage from './pages/ApprovalsPage';
import SettingsPage from './pages/SettingsPage';
import DeepAgentPage from './pages/DeepAgentPage';
import OAuthCallbackPage from './pages/OAuthCallbackPage';
import { useUIStore } from './stores/uiStore';

export default function App() {
  const hydrateMobile = useUIStore((s) => s.hydrateMobile);

  useEffect(() => {
    return hydrateMobile();
  }, [hydrateMobile]);

  return (
    <BrowserRouter>
      <Routes>
        <Route path="/signin" element={<SignInPage />} />
        <Route path="/signup" element={<SignUpPage />} />
        <Route path="/forgot-password" element={<ForgotPasswordPage />} />
        <Route path="/reset-password" element={<ResetPasswordPage />} />
        <Route element={<AuthGuard />}>
          <Route element={<AppLayout />}>
            <Route path="/" element={<HomePage />} />
            <Route path="/threads/:conversationId?" element={<ThreadsPage />} />
            <Route path="/position/:positionId" element={<PositionChatPage />} />
            <Route path="/approvals" element={<ApprovalsPage />} />
            <Route path="/deep-agent/:conversationId?" element={<DeepAgentPage />} />
            <Route path="/settings" element={<SettingsPage />} />
            <Route path="/oauth/callback" element={<OAuthCallbackPage />} />
          </Route>
        </Route>
      </Routes>
    </BrowserRouter>
  );
}
