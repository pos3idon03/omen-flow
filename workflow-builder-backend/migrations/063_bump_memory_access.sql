-- RPC to atomically increment a memory's access_count.
CREATE OR REPLACE FUNCTION bump_memory_access(mid UUID)
RETURNS VOID
LANGUAGE sql
AS $$
    UPDATE workflow_memories
    SET access_count = access_count + 1,
        updated_at = now()
    WHERE id = mid;
$$;
