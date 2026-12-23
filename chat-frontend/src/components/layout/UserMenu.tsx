import { useState, useRef, useEffect } from 'react';
import { useNavigate } from 'react-router-dom';
import { User, Settings, LogOut } from 'lucide-react';
import { useUIStore } from '../../stores/uiStore';
import Pop from '../shared/Pop';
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
        className="flex items-center gap-2 px-3 h-9 rounded-md hover:bg-surface-sunken transition-colors"
        aria-label="User menu"
      >
        <User size={18} className="text-ink" />
        {user?.username && (
          <span className="text-sm font-medium text-ink max-w-[120px] truncate">
            {user.username}
          </span>
        )}
      </button>

      {open && (
        <Pop className="menu absolute right-0 top-full mt-2 w-48 origin-top-right">
          <button
            onClick={handleSettings}
            className="menu-item"
          >
            <Settings size={16} />
            Settings
          </button>
          <div className="my-1 border-t border-line" />
          <button
            onClick={handleLogout}
            className="menu-item"
          >
            <LogOut size={16} />
            Logout
          </button>
        </Pop>
      )}
    </div>
  );
}
