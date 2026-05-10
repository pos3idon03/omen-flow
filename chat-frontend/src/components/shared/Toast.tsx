import { useUIStore } from '../../stores/uiStore';
import { X, CheckCircle, AlertCircle, Info } from 'lucide-react';

const icons = {
  success: <CheckCircle size={18} className="text-spotify-green" />,
  error: <AlertCircle size={18} className="text-spotify-red" />,
  info: <Info size={18} className="text-blue-400" />,
};

export default function ToastContainer() {
  const toasts = useUIStore((s) => s.toasts);
  const removeToast = useUIStore((s) => s.removeToast);
  const isMobile = useUIStore((s) => s.isMobile);

  if (toasts.length === 0) return null;

  return (
    <div className={`fixed z-[100] flex flex-col gap-2 ${
      isMobile
        ? 'bottom-16 left-3 right-3 pb-safe'
        : 'bottom-6 right-6'
    }`}>
      {toasts.map((t) => (
        <div
          key={t.id}
          className={`flex items-center gap-3 bg-spotify-gray border border-spotify-lightgray
            rounded-lg px-4 py-3 shadow-xl animate-slide-up ${isMobile ? 'w-full' : 'min-w-[300px]'}`}
        >
          {icons[t.type]}
          <span className="flex-1 text-sm text-spotify-white">{t.message}</span>
          <button
            onClick={() => removeToast(t.id)}
            className="text-spotify-lightgray hover:text-spotify-white shrink-0"
          >
            <X size={14} />
          </button>
        </div>
      ))}
    </div>
  );
}
