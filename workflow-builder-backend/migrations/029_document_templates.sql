-- ============================================================
-- Document Templates – reusable file templates for workflows
-- Stores metadata for uploaded templates (presentations,
-- newsletters, spreadsheets, reports, etc.) that agents can
-- reference at runtime.
-- ============================================================

CREATE TABLE IF NOT EXISTS public.document_templates (
    id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    name          text NOT NULL,
    category      text NOT NULL CHECK (category IN (
                    'presentation', 'newsletter', 'spreadsheet', 'report', 'other'
                  )),
    file_type     text NOT NULL,
    file_size     bigint NOT NULL DEFAULT 0,
    storage_path  text NOT NULL,
    description   text DEFAULT '',
    tags          text[] DEFAULT '{}',
    is_default    boolean NOT NULL DEFAULT false,
    created_at    timestamptz NOT NULL DEFAULT now(),
    updated_at    timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_document_templates_category
    ON public.document_templates(category);

-- Grant access to Supabase roles
GRANT ALL ON TABLE public.document_templates TO anon, authenticated, service_role;

-- Notify PostgREST to refresh its schema cache
NOTIFY pgrst, 'reload schema';
