import { useAuthStore } from '../stores/authStore';

/** Signs in a person with this platform role (null: no role yet). */
export function asRole(platform_role: string | null) {
  useAuthStore.setState({
    user: { id: 'u-1', username: 'ana', email: 'ana@x.com', platform_role, workflow_access: [] },
  });
}
