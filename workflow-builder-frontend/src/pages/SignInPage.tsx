import { useState } from 'react';
import { Link, useNavigate, useLocation } from 'react-router-dom';
import * as authApi from '../api/auth';
import { useAuthStore } from '../stores/authStore';
import Button from '../components/shared/Button';
import Input from '../components/shared/Input';
import AuthLayout from '../components/auth/AuthLayout';
import { isSignupOpen } from '../utils/runtimeConfig';
import { sanitizeRedirectPath } from '../utils/sanitizeRedirect';
import { endedAt } from '../utils/signInEnd';

export default function SignInPage() {
  const navigate = useNavigate();
  const location = useLocation();
  const setSession = useAuthStore((s) => s.setSession);
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const [challengeToken, setChallengeToken] = useState<string | null>(null);
  const [otpCode, setOtpCode] = useState('');

  const [wasAt] = useState(endedAt);
  const from = sanitizeRedirectPath(
    (location.state as { from?: string } | null)?.from ?? wasAt,
  );

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setLoading(true);
    try {
      const res = await authApi.login(email.trim(), password);
      if (authApi.isTwoFactorChallenge(res)) {
        setChallengeToken(res.challenge_token);
      } else {
        setSession(res.access_token, res.user);
        navigate(from, { replace: true });
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Sign in failed');
    } finally {
      setLoading(false);
    }
  };

  const handleVerify2FA = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!challengeToken) return;
    setError(null);
    setLoading(true);
    try {
      const res = await authApi.verify2FALogin(challengeToken, otpCode);
      setSession(res.access_token, res.user);
      navigate(from, { replace: true });
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Verification failed');
    } finally {
      setLoading(false);
    }
  };

  if (challengeToken) {
    return (
      <AuthLayout
        title="Two-Factor Authentication"
        subtitle="Enter the code from your authenticator app."
      >
        <h1 className="text-2xl font-semibold text-spotify-white mb-1">Verify Your Identity</h1>
        <p className="text-sm text-spotify-silver mb-6">
          Enter the 6-digit code from your authenticator app
        </p>
        <form onSubmit={handleVerify2FA} className="space-y-4">
          <Input
            label="Verification Code"
            type="text"
            inputMode="numeric"
            maxLength={6}
            value={otpCode}
            onChange={(e) => setOtpCode(e.target.value.replace(/\D/g, ''))}
            autoComplete="one-time-code"
            placeholder="000000"
            required
          />
          {error && <p role="alert" className="text-sm text-spotify-red">{error}</p>}
          <Button type="submit" className="w-full" disabled={loading || otpCode.length !== 6}>
            {loading ? 'Verifying…' : 'Verify'}
          </Button>
        </form>
        <button
          type="button"
          onClick={() => {
            setChallengeToken(null);
            setOtpCode('');
            setError(null);
          }}
          className="mt-4 block mx-auto text-sm text-spotify-silver hover:text-spotify-green"
        >
          Back to sign in
        </button>
      </AuthLayout>
    );
  }

  return (
    <AuthLayout
      title="Welcome back!"
      subtitle="Sign in to access your existing account."
    >
      <h1 className="text-2xl font-semibold text-spotify-white mb-1">Sign In</h1>
      <p className="text-sm text-spotify-silver mb-6">Enter your credentials to continue</p>
      {wasAt && (
        <p role="status" className="mb-6 rounded-lg border border-spotify-gray bg-spotify-darkgray p-3 text-sm text-spotify-white">
          Your sign-in has ended. Please sign in again to go on where you were.
        </p>
      )}
      <form onSubmit={handleSubmit} className="space-y-4">
        <Input
          label="Email"
          type="email"
          value={email}
          onChange={(e) => setEmail(e.target.value)}
          autoComplete="email"
          required
        />
        <Input
          label="Password"
          type="password"
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          autoComplete="current-password"
          required
        />
        {error && <p role="alert" className="text-sm text-spotify-red">{error}</p>}
        <Button type="submit" className="w-full" disabled={loading}>
          {loading ? 'Signing in…' : 'Sign in'}
        </Button>
      </form>
      <div className="mt-4 text-center">
        <Link to="/forgot-password" className="text-sm text-spotify-silver hover:text-spotify-green">
          Forgot password?
        </Link>
      </div>
      {isSignupOpen() && (
        <p className="mt-4 text-center text-sm text-spotify-silver">
          No account?{' '}
          <Link to="/signup" className="text-spotify-green hover:underline">
            Sign up
          </Link>
        </p>
      )}
    </AuthLayout>
  );
}
