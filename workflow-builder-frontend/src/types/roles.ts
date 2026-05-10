export type PlatformRoleType = 'SuperAdmin' | 'Admin' | 'Builder' | 'Viewer';

export type WorkflowAccessLevel = 'Executor' | 'Monitor' | 'None';

export const FULL_ACCESS_ROLES: readonly PlatformRoleType[] = ['SuperAdmin', 'Admin', 'Builder'];

export interface PlatformRole {
  id: string;
  username: string;
  email: string;
  role: PlatformRoleType;
}

export interface UserWithRole {
  id: string;
  username: string;
  email: string;
  created_at: string | null;
  last_sign_in_at: string | null;
  assignment_id: string | null;
  platform_role: PlatformRoleType | null;
}

export interface WorkflowRole {
  id: string;
  username: string;
  email: string;
  workflow_id: string;
  workflow_name: string;
  access_level: WorkflowAccessLevel;
}

export interface OperationalRoleMember {
  id: string;
  role_id: string;
  user_id: string;
  username: string;
  email: string;
}

export interface OperationalRole {
  id: string;
  name: string;
  description: string;
  members: OperationalRoleMember[];
}
