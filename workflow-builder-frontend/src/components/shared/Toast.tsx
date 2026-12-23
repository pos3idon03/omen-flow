import { useUIStore } from '../../stores/uiStore';
import { X, CheckCircle, AlertCircle, Info } from 'lucide-react';
import Pop from './Pop';

const icons = {
  success: <CheckCircle size={18} className="shrink-0 text-success" aria-hidden />,
  error: <AlertCircle size={18} className="shrink-0 text-danger" aria-hidden />,
  info: <Info size={18} className="shrink-0 text-info" aria-hidden />,
};

export default function ToastContainer() {
  const toasts = useUIStore((s) => s.toasts);
  const removeToast = useUIStore((s) => s.removeToast);

  return (
    <div
      aria-live="polite"
      className="pointer-events-none fixed bottom-[var(--toast-offset,1rem)] left-4 right-4 z-[100] flex flex-col gap-2 pb-[env(safe-area-inset-bottom)] sm:left-auto sm:right-6"
    >
      {toasts.map((t) => (
        <Pop key={t.id} className="toast pointer-events-auto sm:min-w-[300px] sm:max-w-md">
          {icons[t.type]}
          <span className="min-w-0 flex-1 break-words">{t.message}</span>
          <button type="button" onClick={() => removeToast(t.id)} aria-label="Dismiss" className="btn btn-ghost h-7 w-7 shrink-0 p-0">
            <X size={14} aria-hidden />
          </button>
        </Pop>
      ))}
    </div>
  );
}
