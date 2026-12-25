-- ============================================================
-- DROP ALL — Wipes all application tables, functions, triggers,
-- and the auth_gateway schema so run-migrations.sh starts fresh.
-- ============================================================

-- Disable triggers during drop to avoid FK cascading issues
SET session_replication_role = 'replica';

-- ============================================================
-- 1. Drop public tables (reverse dependency order)
-- ============================================================

DROP TABLE IF EXISTS public._migrations_applied CASCADE;

DROP TABLE IF EXISTS public.workflow_memories CASCADE;
DROP TABLE IF EXISTS public.job_position_agents CASCADE;
DROP TABLE IF EXISTS public.job_position_workflows CASCADE;
DROP TABLE IF EXISTS public.job_positions CASCADE;
DROP TABLE IF EXISTS public.workflow_accuracy_runs CASCADE;
DROP TABLE IF EXISTS public.workflow_golden_scenarios CASCADE;
DROP TABLE IF EXISTS public.evaluations CASCADE;
DROP TABLE IF EXISTS public.run_origins CASCADE;
DROP TABLE IF EXISTS public.pending_route_selections CASCADE;
DROP TABLE IF EXISTS public.workflow_planner_messages CASCADE;
DROP TABLE IF EXISTS public.workflow_planner_conversations CASCADE;
DROP TABLE IF EXISTS public.agent_planner_messages CASCADE;
DROP TABLE IF EXISTS public.agent_planner_conversations CASCADE;
DROP TABLE IF EXISTS public.agent_chat_history CASCADE;
DROP TABLE IF EXISTS public.standalone_agents CASCADE;
DROP TABLE IF EXISTS public.document_templates CASCADE;
DROP TABLE IF EXISTS public.llm_vendors CASCADE;
DROP TABLE IF EXISTS public.logger_activity CASCADE;
DROP TABLE IF EXISTS public.approvals CASCADE;
DROP TABLE IF EXISTS public.operational_role_members CASCADE;
DROP TABLE IF EXISTS public.operational_roles CASCADE;
DROP TABLE IF EXISTS public.system_settings CASCADE;
DROP TABLE IF EXISTS public.workflow_schedules CASCADE;
DROP TABLE IF EXISTS public.rag_evaluation_results CASCADE;
DROP TABLE IF EXISTS public.rag_ground_truth_questions CASCADE;
DROP TABLE IF EXISTS public.rag_embeddings CASCADE;
DROP TABLE IF EXISTS public.rag_documents CASCADE;
DROP TABLE IF EXISTS public.rag_stores CASCADE;
DROP TABLE IF EXISTS public.pending_interrupts CASCADE;
DROP TABLE IF EXISTS public.routing_logs CASCADE;
DROP TABLE IF EXISTS public.trigger_channels CASCADE;
DROP TABLE IF EXISTS public.chat_messages CASCADE;
DROP TABLE IF EXISTS public.chat_conversations CASCADE;
DROP TABLE IF EXISTS public.prompts CASCADE;
DROP TABLE IF EXISTS public.composio_added_apps CASCADE;
DROP TABLE IF EXISTS public.composio_connections CASCADE;
DROP TABLE IF EXISTS public.composio_removals CASCADE;
DROP TABLE IF EXISTS public.tools CASCADE;
DROP TABLE IF EXISTS public.llm_configs CASCADE;
DROP TABLE IF EXISTS public.edges CASCADE;
DROP TABLE IF EXISTS public.nodes CASCADE;
DROP TABLE IF EXISTS public.departments CASCADE;
DROP TABLE IF EXISTS public.workflows CASCADE;

-- ============================================================
-- 2. Drop functions
-- ============================================================

DROP FUNCTION IF EXISTS public.keyword_search_rag_embeddings(TEXT, INT, UUID);
DROP FUNCTION IF EXISTS public.keyword_search_rag_embeddings(TEXT, INT, UUID, TEXT);
DROP FUNCTION IF EXISTS public.match_workflow_memories(VECTOR, INT, UUID, TEXT);
DROP FUNCTION IF EXISTS public.bump_memory_access(UUID);
DROP FUNCTION IF EXISTS public.rag_embeddings_tsv_trigger();
DROP FUNCTION IF EXISTS public.match_rag_embeddings;
DROP FUNCTION IF EXISTS public.keep_composio_removal() CASCADE;
DROP FUNCTION IF EXISTS public.forget_composio_connections() CASCADE;  -- with its trigger on auth.users

-- ============================================================
-- 3. Drop auth_gateway schema (types + tables in one shot)
-- ============================================================

DROP SCHEMA IF EXISTS auth_gateway CASCADE;

-- Re-enable triggers
SET session_replication_role = 'origin';
