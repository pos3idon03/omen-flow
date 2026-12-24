-- Images, logos and color palettes among the templates ("Templates / Artifacts" in Settings).
-- A palette is only its colors: storage_path and file_type are ''. All others have a file and no colors.
--
-- The file check is NOT VALID: it holds for each row written from now on, but old rows are not looked at.
-- The backend always wrote a path and a type, so only a row made by hand could lack them, and such a row
-- must not stop the update of a server. It can be read and deleted, but not changed until it has both.
--
-- Safe to repeat. deployment/scripts/schema_backend.sql holds the same statements.
-- Locks document_templates, a table of some dozens of rows, for a moment to check them. Rewrites no rows.
-- To undo: delete the rows of the three new categories (and the files of the images and logos), drop the
-- columns colors, width and height and document_templates_file_check, and add the category check of 029 again.
ALTER TABLE public.document_templates
    ADD COLUMN IF NOT EXISTS colors jsonb NOT NULL DEFAULT '[]',
    ADD COLUMN IF NOT EXISTS width  integer,
    ADD COLUMN IF NOT EXISTS height integer,
    DROP CONSTRAINT IF EXISTS document_templates_category_check,
    ADD CONSTRAINT document_templates_category_check CHECK (category IN (
        'presentation', 'newsletter', 'spreadsheet', 'report', 'other', 'image', 'logo', 'palette')),
    -- strict: else a color inside a second array counts as one
    DROP CONSTRAINT IF EXISTS document_templates_colors_check,
    ADD CONSTRAINT document_templates_colors_check CHECK (CASE
        WHEN category <> 'palette' THEN colors = '[]'
        WHEN jsonb_typeof(colors) <> 'array' THEN false
        ELSE jsonb_array_length(colors) BETWEEN 1 AND 12
            AND jsonb_array_length(colors) = jsonb_array_length(jsonb_path_query_array(colors,
                'strict $[*] ? (@.name like_regex "\\S" && @.hex like_regex "^#[0-9A-Fa-f]{6}$")'))
        END),
    DROP CONSTRAINT IF EXISTS document_templates_file_check,
    ADD CONSTRAINT document_templates_file_check CHECK (
        (category = 'palette') = (storage_path = '') AND (category = 'palette') = (file_type = '')) NOT VALID,
    DROP CONSTRAINT IF EXISTS document_templates_dimensions_check,
    ADD CONSTRAINT document_templates_dimensions_check CHECK (num_nulls(width, height) = 2
        OR (category IN ('image', 'logo') AND num_nulls(width, height) = 0 AND width > 0 AND height > 0));

COMMENT ON COLUMN public.document_templates.colors IS
    'Of a palette: 1 to 12 of {"name": "Red", "hex": "#DC1C2E"}. [] for all others.';
COMMENT ON COLUMN public.document_templates.width IS
    'Pixels, of an image or logo, together with height. NULL: not known, or not a picture.';

NOTIFY pgrst, 'reload schema';
