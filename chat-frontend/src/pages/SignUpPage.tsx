import { useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import * as authApi from '../api/auth';
import { useAuthStore } from '../stores/authStore';
import Button from '../components/shared/Button';
import Input from '../components/shared/Input';
import AuthLayout from '../components/auth/AuthLayout';
import { isSignupOpen } from '../utils/runtimeConfig';

export default function SignUpPage() {
  const navigate = useNavigate();
  const setSession = useAuthStore((s) => s.setSession);
  const [username, setUsername] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setLoading(true);
    try {
      const res = await authApi.signup(username.trim(), email.trim(), password);
      setSession(res.access_token, res.user);
      navigate('/', { replace: true });
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Sign up failed');
    } finally {
      setLoading(false);
    }
  };

  if (!isSignupOpen()) {
    return (
      <AuthLayout title="Join OMEN" subtitle="Accounts here are added by an administrator.">
        <h1 className="text-2xl font-semibold text-spotify-white mb-1">Create Account</h1>
        <p className="text-sm text-spotify-silver mb-6">
          Sign-up is closed. Ask an administrator to add you.
        </p>
        <Link to="/signin" className="text-sm text-spotify-green hover:underline">
          Sign in
        </Link>
      </AuthLayout>
    );
  }

  return (
    <AuthLayout
      title="Join OMEN"
      subtitle="Create an account to get started."
    >
      <h1 className="text-2xl font-semibold text-spotify-white mb-1">Create Account</h1>
      <p className="text-sm text-spotify-silver mb-6">Fill in your details below</p>
      <form onSubmit={handleSubmit} className="space-y-4">
        <Input
          label="Username"
          value={username}
          onChange={(e) => setUsername(e.target.value)}
          autoComplete="username"
          required
        />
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
          autoComplete="new-password"
          minLength={8}
          required
        />
        {error && <p role="alert" className="text-sm text-spotify-red">{error}</p>}
        <Button type="submit" className="w-full" disabled={loading}>
          {loading ? 'Creating…' : 'Sign up'}
        </Button>
      </form>
      <p className="mt-6 text-center text-sm text-spotify-silver">
        Already have an account?{' '}
        <Link to="/signin" className="text-spotify-green hover:underline">
          Sign in
        </Link>
      </p>
    </AuthLayout>
  );
}
