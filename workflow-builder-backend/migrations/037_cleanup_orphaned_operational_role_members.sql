-- Remove operational role memberships for users that no longer exist in auth.users.
-- This repairs stale assignments left behind after user deletion.

DELETE FROM public.operational_role_members m
WHERE NOT EXISTS (
    SELECT 1
    FROM auth.users u
    WHERE u.id = m.user_id
);
