-- Optional reviewer feedback when resolving an approval (approve/reject).

ALTER TABLE public.approvals
    ADD COLUMN IF NOT EXISTS feedback TEXT;

NOTIFY pgrst, 'reload schema';
