import { useEffect } from 'react';
import { Navigate, Outlet, useLocation } from 'react-router-dom';
import { useAuthStore } from '../../stores/authStore';

export default function AuthGuard() {
  const accessToken = useAuthStore((s) => s.accessToken);
  const hydrated = useAuthStore((s) => s.hydrated);
  const location = useLocation();

  useEffect(() => {
    void useAuthStore.getState().hydrateFromStorage();
  }, []);

  if (!hydrated) {
    return (
      <div className="flex h-screen items-center justify-center bg-spotify-black text-spotify-silver text-sm">
        Loading…
      </div>
    );
  }

  if (!accessToken) {
    return <Navigate to="/signin" replace state={{ from: location.pathname }} />;
  }

  return <Outlet />;
}
