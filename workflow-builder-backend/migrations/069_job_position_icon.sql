-- Add icon and icon_color columns to job_positions for visual identification
ALTER TABLE public.job_positions
    ADD COLUMN IF NOT EXISTS icon text NOT NULL DEFAULT 'Briefcase';

ALTER TABLE public.job_positions
    ADD COLUMN IF NOT EXISTS icon_color text NOT NULL DEFAULT 'bg-slate-500';

NOTIFY pgrst, 'reload schema';
