-- No-op: the updated_at trigger was for an older local users table. auth.users (000_users.sql) is
-- kept by the gateway, which sets updated_at itself on each change.
SELECT 1;
