import { useEffect } from 'react';
import { Navigate, Outlet, useLocation } from 'react-router-dom';
import Button from '../shared/Button';
import { useAuthStore } from '../../stores/authStore';

export default function AuthGuard() {
  const accessToken = useAuthStore((s) => s.accessToken);
  const hydrated = useAuthStore((s) => s.hydrated);
  const unreachable = useAuthStore((s) => s.unreachable);
  const location = useLocation();

  useEffect(() => {
    void useAuthStore.getState().hydrateFromStorage();
  }, []);

  if (unreachable) {
    return (
      <div role="alert" className="flex h-screen flex-col items-center justify-center gap-4 bg-spotify-black px-4 text-center text-sm text-spotify-silver">
        <p>The server could not be asked who you are. You are still signed in.</p>
        <Button size="sm" onClick={() => void useAuthStore.getState().hydrateFromStorage()}>Try again</Button>
      </div>
    );
  }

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
