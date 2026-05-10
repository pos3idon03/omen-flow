import { useState } from 'react';
import { Eye, EyeOff } from 'lucide-react';
import * as authApi from '../../api/auth';

export default function ChangePasswordForm() {
  const [currentPassword, setCurrentPassword] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [showCurrent, setShowCurrent] = useState(false);
  const [showNew, setShowNew] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState(false);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (newPassword !== confirmPassword) {
      setError('Passwords do not match');
      return;
    }
    if (newPassword.length < 8) {
      setError('New password must be at least 8 characters');
      return;
    }
    setError(null);
    setLoading(true);
    try {
      await authApi.changePassword(currentPassword, newPassword);
      setSuccess(true);
      setCurrentPassword('');
      setNewPassword('');
      setConfirmPassword('');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to change password');
    } finally {
      setLoading(false);
    }
  };

  return (
    <form onSubmit={handleSubmit} className="space-y-3">
      <div className="relative">
        <label className="block text-xs text-spotify-silver mb-1">Current Password</label>
        <input
          type={showCurrent ? 'text' : 'password'}
          value={currentPassword}
          onChange={(e) => setCurrentPassword(e.target.value)}
          className="spotify-input w-full pr-10"
          required
        />
        <button
          type="button"
          className="absolute right-2 top-7 text-spotify-silver hover:text-spotify-white"
          onClick={() => setShowCurrent(!showCurrent)}
        >
          {showCurrent ? <EyeOff size={16} /> : <Eye size={16} />}
        </button>
      </div>
      <div className="relative">
        <label className="block text-xs text-spotify-silver mb-1">New Password</label>
        <input
          type={showNew ? 'text' : 'password'}
          value={newPassword}
          onChange={(e) => setNewPassword(e.target.value)}
          className="spotify-input w-full pr-10"
          minLength={8}
          required
        />
        <button
          type="button"
          className="absolute right-2 top-7 text-spotify-silver hover:text-spotify-white"
          onClick={() => setShowNew(!showNew)}
        >
          {showNew ? <EyeOff size={16} /> : <Eye size={16} />}
        </button>
      </div>
      <div>
        <label className="block text-xs text-spotify-silver mb-1">Confirm New Password</label>
        <input
          type="password"
          value={confirmPassword}
          onChange={(e) => setConfirmPassword(e.target.value)}
          className="spotify-input w-full"
          minLength={8}
          required
        />
      </div>
      {error && <p className="text-xs text-spotify-red">{error}</p>}
      {success && <p className="text-xs text-green-400">Password updated successfully!</p>}
      <button
        type="submit"
        disabled={loading}
        className="px-4 py-2 rounded bg-spotify-green text-white text-sm font-medium hover:opacity-90 disabled:opacity-50"
      >
        {loading ? 'Updating…' : 'Update Password'}
      </button>
    </form>
  );
}
