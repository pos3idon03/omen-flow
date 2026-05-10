import { useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import * as authApi from '../api/auth';
import Button from '../components/shared/Button';
import Input from '../components/shared/Input';
import AuthLayout from '../components/auth/AuthLayout';

export default function ResetPasswordPage() {
  const [searchParams] = useSearchParams();
  const token = searchParams.get('token') || '';

  const [newPassword, setNewPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [success, setSuccess] = useState(false);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (newPassword !== confirmPassword) {
      setError('Passwords do not match');
      return;
    }
    if (newPassword.length < 8) {
      setError('Password must be at least 8 characters');
      return;
    }
    setError(null);
    setLoading(true);
    try {
      await authApi.resetPassword(token, newPassword);
      setSuccess(true);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Reset failed');
    } finally {
      setLoading(false);
    }
  };

  if (!token) {
    return (
      <AuthLayout
        title="Invalid Link"
        subtitle="This password reset link is not valid."
      >
        <h1 className="text-2xl font-semibold text-spotify-white mb-4">Invalid Reset Link</h1>
        <p className="text-sm text-spotify-silver mb-6">
          The reset link is missing or malformed. Please request a new one.
        </p>
        <Link
          to="/forgot-password"
          className="inline-block w-full text-center py-2 rounded bg-spotify-green text-white font-medium hover:opacity-90"
        >
          Request New Reset Link
        </Link>
      </AuthLayout>
    );
  }

  return (
    <AuthLayout
      title="Set New Password"
      subtitle="Choose a strong password for your account."
    >
      <h1 className="text-2xl font-semibold text-spotify-white mb-1">Reset Password</h1>

      {success ? (
        <>
          <p className="text-sm text-spotify-silver mb-6">
            Your password has been reset successfully.
          </p>
          <Link
            to="/signin"
            className="inline-block w-full text-center py-2 rounded bg-spotify-green text-white font-medium hover:opacity-90"
          >
            Sign In
          </Link>
        </>
      ) : (
        <>
          <p className="text-sm text-spotify-silver mb-6">Enter your new password below.</p>
          <form onSubmit={handleSubmit} className="space-y-4">
            <Input
              label="New Password"
              type="password"
              value={newPassword}
              onChange={(e) => setNewPassword(e.target.value)}
              autoComplete="new-password"
              minLength={8}
              required
            />
            <Input
              label="Confirm Password"
              type="password"
              value={confirmPassword}
              onChange={(e) => setConfirmPassword(e.target.value)}
              autoComplete="new-password"
              minLength={8}
              required
            />
            {error && <p className="text-sm text-spotify-red">{error}</p>}
            <Button type="submit" className="w-full" disabled={loading}>
              {loading ? 'Resetting…' : 'Reset Password'}
            </Button>
          </form>
        </>
      )}
    </AuthLayout>
  );
}
