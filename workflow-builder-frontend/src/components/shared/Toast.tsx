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

  if (toasts.length === 0) return null;

  return (
    <div className="fixed bottom-4 right-4 left-4 sm:left-auto sm:bottom-6 sm:right-6 z-[100] flex flex-col gap-2">
      {toasts.map((t) => (
        <div
          key={t.id}
          className="flex items-center gap-3 bg-spotify-gray border border-spotify-line
            rounded-lg px-4 py-3 shadow-xl sm:min-w-[300px] animate-slide-up"
        >
          {icons[t.type]}
          <span className="flex-1 text-sm text-spotify-white">{t.message}</span>
          <button
            onClick={() => removeToast(t.id)}
            className="text-spotify-lightgray hover:text-spotify-white"
          >
            <X size={14} />
          </button>
        </div>
      ))}
    </div>
  );
}
