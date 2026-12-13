-- Indexes for the searches of approvals that read the whole table until now.
-- The names of the functions are those of app/dal/approval_dal.py.
-- Safe to repeat; needs no outer transaction (migrate.sh wraps it in one,
-- run-migrations.sh runs the collected schema statement by statement).
--
-- Nothing can be written to approvals while these are built: well under a
-- second for 10,000 rows. CONCURRENTLY would avoid that, but cannot run in the
-- transaction of migrate.sh.
--
-- logger_activity gets none. Its searches by thread and time, and by type and
-- time, also the newest record per thread for Live Runs, are served by
-- idx_logger_activity_thread_created and idx_logger_activity_event_created (026).

-- list_on_thread, list_for_thread: each stop, each answer, each question of a run.
-- A thread has a handful of approvals, so sorting them needs no second column.
CREATE INDEX IF NOT EXISTS idx_approvals_thread
    ON public.approvals(thread_id);

-- list_for_plan: when a plan ends, is stopped or goes on. Most approvals belong to no plan.
CREATE INDEX IF NOT EXISTS idx_approvals_plan_run
    ON public.approvals((metadata->>'plan_run_id'))
    WHERE metadata->>'plan_run_id' IS NOT NULL;

-- list_resolved: the repair pass of the scheduler, every 30 seconds, and the clean-up of shared files.
CREATE INDEX IF NOT EXISTS idx_approvals_resolved
    ON public.approvals(resolved_at);

-- list_resumes_given_up: the same pass. It looks at all answers older than a day, where
-- the index above does not help. This one holds only the answers that did not reach their
-- run, so it stays almost empty. It can serve only searches that ask for all three
-- conditions, as list_resumes_never_queued and list_resumes_never_started do too.
CREATE INDEX IF NOT EXISTS idx_approvals_not_resumed
    ON public.approvals(resolved_at)
    WHERE status IN ('approved', 'rejected')
      AND metadata->>'resume_started_at' IS NULL
      AND metadata->>'resume_given_up_at' IS NULL;
