CREATE SCHEMA IF NOT EXISTS auth_gateway;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_type t JOIN pg_namespace n ON n.oid = t.typnamespace
                   WHERE t.typname = 'platform_role_type' AND n.nspname = 'auth_gateway') THEN
        CREATE TYPE auth_gateway.platform_role_type AS ENUM (
            'SuperAdmin',
            'Admin',
            'Builder',
            'Viewer'
        );
    END IF;
END$$;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_type t JOIN pg_namespace n ON n.oid = t.typnamespace
                   WHERE t.typname = 'workflow_access_level' AND n.nspname = 'auth_gateway') THEN
        CREATE TYPE auth_gateway.workflow_access_level AS ENUM (
            'Executor',
            'Monitor',
            'None'
        );
    END IF;
END$$;

CREATE TABLE IF NOT EXISTS auth_gateway.platform_role_assignments (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    role auth_gateway.platform_role_type NOT NULL,
    UNIQUE (user_id)
);

CREATE TABLE IF NOT EXISTS auth_gateway.workflow_role_assignments (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    workflow_id TEXT NOT NULL,
    workflow_name TEXT NOT NULL DEFAULT '',
    access_level auth_gateway.workflow_access_level NOT NULL,
    UNIQUE (user_id, workflow_id)
);

CREATE INDEX IF NOT EXISTS idx_workflow_roles_user
    ON auth_gateway.workflow_role_assignments(user_id);
CREATE INDEX IF NOT EXISTS idx_platform_roles_user
    ON auth_gateway.platform_role_assignments(user_id);
