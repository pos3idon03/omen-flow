import { useState, useRef, useEffect } from 'react';
import { useNavigate } from 'react-router-dom';
import { User, Settings, LogOut } from 'lucide-react';
import { useUIStore } from '../../stores/uiStore';
import { useAuthStore } from '../../stores/authStore';

export default function UserMenu() {
  const [open, setOpen] = useState(false);
  const menuRef = useRef<HTMLDivElement>(null);
  const navigate = useNavigate();
  const addToast = useUIStore((s) => s.addToast);
  const clearSession = useAuthStore((s) => s.clearSession);
  const user = useAuthStore((s) => s.user);

  useEffect(() => {
    function handleClickOutside(e: MouseEvent) {
      if (menuRef.current && !menuRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    }
    document.addEventListener('mousedown', handleClickOutside);
    return () => document.removeEventListener('mousedown', handleClickOutside);
  }, []);

  function handleSettings() {
    setOpen(false);
    navigate('/settings');
  }

  function handleLogout() {
    setOpen(false);
    clearSession();
    addToast('Logged out successfully', 'info');
    navigate('/signin');
  }

  return (
    <div ref={menuRef} className="relative">
      <button
        onClick={() => setOpen((prev) => !prev)}
        className="flex items-center gap-2 px-3 h-9 rounded-full
          bg-spotify-gray hover:bg-spotify-lightgray transition-colors"
        aria-label="User menu"
      >
        <User size={18} className="text-spotify-white" />
        {user?.username && (
          <span className="text-sm font-medium text-spotify-white max-w-[120px] truncate">
            {user.username}
          </span>
        )}
      </button>

      {open && (
        <div
          className="absolute right-0 top-full mt-2 w-48 rounded-lg bg-spotify-darkgray
            border border-spotify-gray shadow-xl z-50 py-1 animate-in fade-in"
        >
          <button
            onClick={handleSettings}
            className="w-full flex items-center gap-3 px-4 py-2.5 text-sm text-spotify-silver
              hover:text-spotify-white hover:bg-spotify-gray/60 transition-colors"
          >
            <Settings size={16} />
            Settings
          </button>
          <div className="mx-3 border-t border-spotify-gray" />
          <button
            onClick={handleLogout}
            className="w-full flex items-center gap-3 px-4 py-2.5 text-sm text-spotify-silver
              hover:text-spotify-red hover:bg-spotify-gray/60 transition-colors"
          >
            <LogOut size={16} />
            Logout
          </button>
        </div>
      )}
    </div>
  );
}
