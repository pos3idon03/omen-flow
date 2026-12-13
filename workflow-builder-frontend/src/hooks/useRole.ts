import { useAuthStore } from '../stores/authStore';
import { FULL_ACCESS_ROLES } from '../types/roles';

/** Whether the person may change things (Builder and above). The server decides; this only hides. */
export function useCanBuild(): boolean {
  const role = useAuthStore((s) => s.user?.platform_role);
  return FULL_ACCESS_ROLES.some((r) => r === role);
}

/** Whether the person may appoint, change or remove a SuperAdmin. */
export function useIsSuperAdmin(): boolean {
  return useAuthStore((s) => s.user?.platform_role) === 'SuperAdmin';
}

/** Whether the person may change who has which role. */
export function useIsAdmin(): boolean {
  const role = useAuthStore((s) => s.user?.platform_role);
  return role === 'Admin' || role === 'SuperAdmin';
}
