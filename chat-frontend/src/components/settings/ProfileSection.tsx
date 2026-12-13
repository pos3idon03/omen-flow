import { useState, useRef, useCallback, useMemo } from 'react';
import {
  Camera,
  Check,
  Loader2,
  Pencil,
  Upload,
  X,
  User,
  Bot,
  Cat,
  Dog,
  Fish,
  Bird,
  Skull,
  Flame,
  Star,
  Heart,
  Rocket,
  Zap,
} from 'lucide-react';
import * as authApi from '../../api/auth';
import { useAuthStore } from '../../stores/authStore';
import { usePicture } from '../../hooks/usePicture';

const PRESET_AVATARS: { id: string; icon: typeof User; label: string; bg: string }[] = [
  { id: 'avatar:user', icon: User, label: 'Default', bg: 'bg-slate-500' },
  { id: 'avatar:bot', icon: Bot, label: 'Robot', bg: 'bg-blue-500' },
  { id: 'avatar:cat', icon: Cat, label: 'Cat', bg: 'bg-amber-500' },
  { id: 'avatar:dog', icon: Dog, label: 'Dog', bg: 'bg-orange-500' },
  { id: 'avatar:fish', icon: Fish, label: 'Fish', bg: 'bg-cyan-500' },
  { id: 'avatar:bird', icon: Bird, label: 'Bird', bg: 'bg-emerald-500' },
  { id: 'avatar:skull', icon: Skull, label: 'Skull', bg: 'bg-gray-700' },
  { id: 'avatar:flame', icon: Flame, label: 'Flame', bg: 'bg-red-500' },
  { id: 'avatar:star', icon: Star, label: 'Star', bg: 'bg-yellow-500' },
  { id: 'avatar:heart', icon: Heart, label: 'Heart', bg: 'bg-pink-500' },
  { id: 'avatar:rocket', icon: Rocket, label: 'Rocket', bg: 'bg-indigo-500' },
  { id: 'avatar:zap', icon: Zap, label: 'Zap', bg: 'bg-violet-500' },
];

function getPresetAvatar(avatarUrl: string) {
  return PRESET_AVATARS.find((a) => a.id === avatarUrl);
}

function isPresetAvatar(url: string): boolean {
  return url.startsWith('avatar:');
}

interface AvatarDisplayProps {
  avatarUrl: string;
  displayName: string;
  username: string;
  size?: 'sm' | 'lg';
}

function AvatarDisplay({ avatarUrl, displayName, username, size = 'lg' }: AvatarDisplayProps) {
  const dim = size === 'lg' ? 'w-24 h-24' : 'w-10 h-10';
  const iconSize = size === 'lg' ? 40 : 20;
  const textSize = size === 'lg' ? 'text-3xl' : 'text-sm';
  const fallbackName = displayName || username;
  const find = useMemo(
    () => (avatarUrl && !isPresetAvatar(avatarUrl) ? () => Promise.resolve(avatarUrl) : undefined),
    [avatarUrl],
  );
  const { src } = usePicture(find);

  if (src) {
    return (
      <img
        src={src}
        alt={fallbackName}
        className={`${dim} rounded-full object-cover ring-2 ring-spotify-gray`}
      />
    );
  }

  const preset = avatarUrl ? getPresetAvatar(avatarUrl) : null;
  if (preset) {
    const Icon = preset.icon;
    return (
      <div
        className={`${dim} rounded-full ${preset.bg} flex items-center justify-center ring-2 ring-spotify-gray`}
      >
        <Icon size={iconSize} className="text-white" />
      </div>
    );
  }

  const initials = fallbackName
    .split(' ')
    .map((w) => w[0])
    .join('')
    .slice(0, 2)
    .toUpperCase();

  if (initials) {
    return (
      <div
        className={`${dim} rounded-full bg-spotify-green flex items-center justify-center ring-2 ring-spotify-gray`}
      >
        <span className={`${textSize} font-bold text-white`}>{initials}</span>
      </div>
    );
  }

  return (
    <div
      className={`${dim} rounded-full bg-spotify-gray flex items-center justify-center ring-2 ring-spotify-gray`}
    >
      <User size={iconSize} className="text-spotify-silver" />
    </div>
  );
}

export default function ProfileSection() {
  const user = useAuthStore((s) => s.user);
  const refreshMe = useAuthStore((s) => s.refreshMe);

  const [displayName, setDisplayName] = useState(user?.display_name ?? '');
  const [editingName, setEditingName] = useState(false);
  const [avatarUrl, setAvatarUrl] = useState(user?.avatar_url ?? '');
  const [showAvatarPicker, setShowAvatarPicker] = useState(false);
  const [saving, setSaving] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);

  const clearMessages = () => {
    setError(null);
    setSuccess(null);
  };

  const handleSaveDisplayName = useCallback(async () => {
    clearMessages();
    setSaving(true);
    try {
      await authApi.updateProfile({ display_name: displayName.trim() });
      await refreshMe();
      setEditingName(false);
      setSuccess('Display name updated');
      setTimeout(() => setSuccess(null), 3000);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to update display name');
    } finally {
      setSaving(false);
    }
  }, [displayName, refreshMe]);

  const handleSelectPreset = useCallback(
    async (presetId: string) => {
      clearMessages();
      setSaving(true);
      try {
        await authApi.updateProfile({ avatar_url: presetId });
        setAvatarUrl(presetId);
        await refreshMe();
        setShowAvatarPicker(false);
        setSuccess('Avatar updated');
        setTimeout(() => setSuccess(null), 3000);
      } catch (err) {
        setError(err instanceof Error ? err.message : 'Failed to update avatar');
      } finally {
        setSaving(false);
      }
    },
    [refreshMe],
  );

  const handleFileUpload = useCallback(
    async (e: React.ChangeEvent<HTMLInputElement>) => {
      const file = e.target.files?.[0];
      if (!file) return;
      clearMessages();
      setUploading(true);
      try {
        const { avatar_url: url } = await authApi.uploadAvatar(file);
        setAvatarUrl(url);
        await refreshMe();
        setShowAvatarPicker(false);
        setSuccess('Photo uploaded');
        setTimeout(() => setSuccess(null), 3000);
      } catch (err) {
        setError(err instanceof Error ? err.message : 'Failed to upload photo');
      } finally {
        setUploading(false);
        if (fileInputRef.current) fileInputRef.current.value = '';
      }
    },
    [refreshMe],
  );

  const handleRemoveAvatar = useCallback(async () => {
    clearMessages();
    setSaving(true);
    try {
      await authApi.updateProfile({ avatar_url: '' });
      setAvatarUrl('');
      await refreshMe();
      setSuccess('Avatar removed');
      setTimeout(() => setSuccess(null), 3000);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to remove avatar');
    } finally {
      setSaving(false);
    }
  }, [refreshMe]);

  if (!user) return null;

  return (
    <div className="space-y-6">
      {/* Avatar + Name header */}
      <div className="flex flex-col items-center gap-4 sm:flex-row sm:items-start sm:gap-6">
        <div className="relative group">
          <AvatarDisplay
            avatarUrl={avatarUrl}
            displayName={displayName}
            username={user.username}
            size="lg"
          />
          <button
            type="button"
            aria-label="Change the avatar"
            aria-expanded={showAvatarPicker}
            onClick={() => {
              clearMessages();
              setShowAvatarPicker(!showAvatarPicker);
            }}
            className="absolute inset-0 rounded-full bg-black/40 opacity-0 group-hover:opacity-100 focus-visible:opacity-100
                       flex items-center justify-center transition-opacity duration-200 cursor-pointer"
          >
            <Camera size={24} className="text-white" />
          </button>
          {/* Nothing is hovered on a phone. */}
          <span className="pointer-events-none absolute bottom-0 right-0 flex h-8 w-8 items-center justify-center rounded-full
            border-2 border-white bg-spotify-green text-white group-hover:opacity-0" aria-hidden>
            <Camera size={14} />
          </span>
        </div>

        <div className="w-full min-w-0 flex-1 pt-1">
          {editingName ? (
            <div className="flex items-center gap-2">
              <input
                type="text"
                aria-label="Display name"
                value={displayName}
                onChange={(e) => setDisplayName(e.target.value)}
                className="spotify-input text-base flex-1 min-w-0"
                placeholder="Enter display name"
                maxLength={100}
                autoFocus
                onKeyDown={(e) => {
                  if (e.key === 'Enter') handleSaveDisplayName();
                  if (e.key === 'Escape') {
                    setDisplayName(user.display_name || '');
                    setEditingName(false);
                  }
                }}
              />
              <button
                type="button"
                aria-label="Save the display name"
                onClick={handleSaveDisplayName}
                disabled={saving}
                className="flex items-center justify-center p-2 rounded-lg bg-spotify-green text-white hover:bg-spotify-green-light
                           disabled:opacity-50 transition-colors"
              >
                {saving ? <Loader2 size={16} className="animate-spin" /> : <Check size={16} />}
              </button>
              <button
                type="button"
                aria-label="Cancel"
                onClick={() => {
                  setDisplayName(user.display_name || '');
                  setEditingName(false);
                }}
                className="flex items-center justify-center p-2 rounded-lg bg-spotify-gray text-spotify-silver hover:text-spotify-white
                           transition-colors"
              >
                <X size={16} />
              </button>
            </div>
          ) : (
            <div className="flex items-center gap-2">
              <h2 className="min-w-0 break-words text-lg font-semibold text-spotify-white">
                {displayName || user.username}
              </h2>
              <button
                type="button"
                aria-label="Change the display name"
                onClick={() => {
                  clearMessages();
                  setEditingName(true);
                }}
                className="flex items-center justify-center p-1 rounded text-spotify-lightgray hover:text-spotify-white transition-colors"
              >
                <Pencil size={14} />
              </button>
            </div>
          )}
          <p className="text-sm text-spotify-lightgray mt-0.5 break-words">{user.email}</p>
          {displayName && displayName !== user.username && (
            <p className="text-xs text-spotify-silver mt-0.5">@{user.username}</p>
          )}
        </div>
      </div>

      {/* Status messages */}
      {error && (
        <div className="text-xs text-spotify-red bg-red-50 border border-red-200 rounded-lg px-3 py-2">
          {error}
        </div>
      )}
      {success && (
        <div className="text-xs text-green-600 bg-green-50 border border-green-200 rounded-lg px-3 py-2">
          {success}
        </div>
      )}

      {/* Avatar picker */}
      {showAvatarPicker && (
        <div className="rounded-xl border border-spotify-gray bg-spotify-darkgray p-4 space-y-4">
          <div className="flex items-center justify-between">
            <h3 className="text-sm font-medium text-spotify-white">Choose an avatar</h3>
            <button
              type="button"
              aria-label="Close"
              onClick={() => setShowAvatarPicker(false)}
              className="flex items-center justify-center p-1 rounded text-spotify-lightgray hover:text-spotify-white transition-colors"
            >
              <X size={16} />
            </button>
          </div>

          {/* Preset grid */}
          <div className="grid grid-cols-4 sm:grid-cols-6 gap-3">
            {PRESET_AVATARS.map((preset) => {
              const Icon = preset.icon;
              const isActive = avatarUrl === preset.id;
              return (
                <button
                  key={preset.id}
                  type="button"
                  onClick={() => handleSelectPreset(preset.id)}
                  disabled={saving}
                  className={`flex flex-col items-center gap-1.5 p-2 rounded-xl transition-all duration-150
                    ${
                      isActive
                        ? 'ring-2 ring-spotify-green bg-spotify-lavender scale-105'
                        : 'hover:bg-spotify-gray hover:scale-105'
                    }
                    disabled:opacity-50`}
                  title={preset.label}
                >
                  <div
                    className={`w-10 h-10 rounded-full ${preset.bg} flex items-center justify-center`}
                  >
                    <Icon size={20} className="text-white" />
                  </div>
                  <span className="text-[10px] text-spotify-silver truncate w-full text-center">
                    {preset.label}
                  </span>
                </button>
              );
            })}
          </div>

          {/* Divider */}
          <div className="flex items-center gap-3">
            <div className="flex-1 h-px bg-spotify-gray" />
            <span className="text-[10px] text-spotify-lightgray uppercase tracking-wider">
              or upload a photo
            </span>
            <div className="flex-1 h-px bg-spotify-gray" />
          </div>

          {/* Upload section */}
          <div className="flex flex-wrap items-center gap-3">
            <button
              type="button"
              onClick={() => fileInputRef.current?.click()}
              disabled={uploading}
              className="flex items-center gap-2 px-4 py-2 rounded-lg border border-dashed border-spotify-gray
                         text-sm text-spotify-silver hover:text-spotify-white hover:border-spotify-green
                         transition-colors disabled:opacity-50"
            >
              {uploading ? (
                <Loader2 size={16} className="animate-spin" />
              ) : (
                <Upload size={16} />
              )}
              {uploading ? 'Uploading...' : 'Upload photo'}
            </button>
            <span className="text-[10px] text-spotify-lightgray">
              JPG, PNG, WebP or GIF. Max 2 MB.
            </span>
            <input
              ref={fileInputRef}
              type="file"
              accept="image/jpeg,image/png,image/webp,image/gif"
              className="hidden"
              onChange={handleFileUpload}
            />
          </div>

          {/* Remove avatar */}
          {avatarUrl && (
            <button
              type="button"
              onClick={handleRemoveAvatar}
              disabled={saving}
              className="text-xs text-spotify-red hover:underline disabled:opacity-50"
            >
              Remove current avatar
            </button>
          )}
        </div>
      )}

      {/* Profile info table */}
      <div className="rounded-xl border border-spotify-gray divide-y divide-spotify-gray">
        <ProfileRow label="Username" value={`@${user.username}`} />
        <ProfileRow label="Email" value={user.email} />
        <ProfileRow
          label="Display name"
          value={displayName || 'Not set'}
          muted={!displayName}
          action={
            <button
              type="button"
              onClick={() => {
                clearMessages();
                setEditingName(true);
              }}
              className="text-xs text-spotify-green hover:text-spotify-green-light transition-colors"
            >
              Edit
            </button>
          }
        />
        <ProfileRow label="Role" value={user.platform_role || 'Member'} />
      </div>
    </div>
  );
}

function ProfileRow({
  label,
  value,
  muted = false,
  action,
}: {
  label: string;
  value: string;
  muted?: boolean;
  action?: React.ReactNode;
}) {
  return (
    <div className="flex flex-col gap-0.5 px-4 py-3 sm:flex-row sm:items-center sm:justify-between sm:gap-0">
      <span className="text-xs text-spotify-silver sm:w-32 sm:shrink-0">{label}</span>
      <div className="flex min-w-0 items-center gap-2 sm:flex-1">
        <span
          className={`text-sm flex-1 min-w-0 break-words ${muted ? 'text-spotify-lightgray italic' : 'text-spotify-white'}`}
        >
          {value}
        </span>
        {action && <div className="shrink-0">{action}</div>}
      </div>
    </div>
  );
}
