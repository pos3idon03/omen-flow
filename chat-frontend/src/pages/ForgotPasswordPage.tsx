import { useState } from 'react';
import { Link } from 'react-router-dom';
import * as authApi from '../api/auth';
import Button from '../components/shared/Button';
import Input from '../components/shared/Input';
import AuthLayout from '../components/auth/AuthLayout';

export default function ForgotPasswordPage() {
  const [email, setEmail] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [submitted, setSubmitted] = useState(false);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setLoading(true);
    try {
      await authApi.forgotPassword(email.trim());
      setSubmitted(true);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Request failed');
    } finally {
      setLoading(false);
    }
  };

  return (
    <AuthLayout
      title="Reset Password"
      subtitle="We'll send you a link to reset your password."
    >
      <h1 className="text-2xl font-semibold text-spotify-white mb-1">Forgot Password</h1>

      {submitted ? (
        <>
          <p className="text-sm text-spotify-silver mb-6">
            If an account exists for <strong>{email}</strong>, a reset link has been sent.
            Check your inbox.
          </p>
          <Link
            to="/signin"
            className="inline-block w-full text-center py-2 rounded bg-spotify-green text-white font-medium hover:opacity-90"
          >
            Back to Sign In
          </Link>
        </>
      ) : (
        <>
          <p className="text-sm text-spotify-silver mb-6">
            Enter your email address and we'll send you a password reset link.
          </p>
          <form onSubmit={handleSubmit} className="space-y-4">
            <Input
              label="Email"
              type="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              autoComplete="email"
              required
            />
            {error && <p className="text-sm text-spotify-red">{error}</p>}
            <Button type="submit" className="w-full" disabled={loading}>
              {loading ? 'Sending…' : 'Send Reset Link'}
            </Button>
          </form>
          <p className="mt-6 text-center text-sm text-spotify-silver">
            Remember your password?{' '}
            <Link to="/signin" className="text-spotify-green hover:underline">
              Sign in
            </Link>
          </p>
        </>
      )}
    </AuthLayout>
  );
}
