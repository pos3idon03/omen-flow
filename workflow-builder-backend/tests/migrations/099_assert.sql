-- Assertions after 099, also for a database made from deployment/scripts. Leaves nothing behind.
\set ON_ERROR_STOP 1
BEGIN;
DO $$
DECLARE
  t regclass := 'public.document_templates';
  found text;
BEGIN
  SELECT string_agg(format('%s %s %s %s', column_name, data_type, is_nullable, column_default), '; ' ORDER BY column_name)
    INTO found FROM information_schema.columns
    WHERE table_schema = 'public' AND table_name = 'document_templates' AND column_name IN ('colors', 'width', 'height');
  ASSERT found = 'colors jsonb NO ''[]''::jsonb; height integer YES ; width integer YES ', format('columns: %s', found);
  -- A second category check would still refuse the new ones.
  SELECT string_agg(conname || CASE WHEN convalidated THEN '' ELSE ' not valid' END, ', ' ORDER BY conname)
    INTO found FROM pg_constraint WHERE conrelid = t AND contype = 'c';
  ASSERT found = 'document_templates_category_check, document_templates_colors_check, '
    'document_templates_dimensions_check, document_templates_file_check not valid', format('checks: %s', found);
END $$;

-- What the backend does, as the backend.
SET LOCAL ROLE service_role;
CREATE FUNCTION pg_temp.accepts(category text, path text, type text, colors jsonb, w int, h int) RETURNS boolean
LANGUAGE plpgsql AS $$
BEGIN
  INSERT INTO public.document_templates (name, category, storage_path, file_type, colors, width, height)
    VALUES ('t', $1, $2, $3, $4, $5, $6);
  RETURN true;
EXCEPTION WHEN check_violation THEN RETURN false; -- any other error fails the test
END $$;

DO $$
DECLARE
  red jsonb := '{"name": "Red", "hex": "#DC1C2E"}';
  r record;
BEGIN
  FOR r IN SELECT * FROM (VALUES
    -- wanted, category, storage_path, file_type, colors, width, height
    (true,  'report',  'a', 'docx', '[]'::jsonb, NULL::int, NULL::int),
    (true,  'image',   'a', 'png',  '[]', 800, 600),
    (true,  'image',   'a', 'png',  '[]', NULL, NULL),
    (true,  'logo',    'a', 'webp', '[]', 1, 1),
    (true,  'palette', '',  '',     jsonb_build_array(red), NULL, NULL),
    (true,  'palette', '',  '',     '[{"name": "Κόκκινο", "hex": "#dc1c2e"}]', NULL, NULL),
    (true,  'palette', '',  '',     (SELECT jsonb_agg(red) FROM generate_series(1, 12)), NULL, NULL),
    (false, 'video',   'a', 'mp4',  '[]', NULL, NULL),
    -- a file for all but a palette
    (false, 'report',  '',  'docx', '[]', NULL, NULL),
    (false, 'image',   'a', '',     '[]', 800, 600),
    (false, 'logo',    '',  '',     '[]', NULL, NULL),
    (false, 'palette', 'a', '',     jsonb_build_array(red), NULL, NULL),
    (false, 'palette', '',  'png',  jsonb_build_array(red), NULL, NULL),
    -- colors for a palette only, 1 to 12
    (false, 'image',   'a', 'png',  jsonb_build_array(red), NULL, NULL),
    (false, 'report',  'a', 'docx', '{}', NULL, NULL),
    (false, 'palette', '',  '',     '[]', NULL, NULL),
    (false, 'palette', '',  '',     (SELECT jsonb_agg(red) FROM generate_series(1, 13)), NULL, NULL),
    (false, 'palette', '',  '',     red, NULL, NULL),
    (false, 'palette', '',  '',     'null', NULL, NULL),
    (false, 'palette', '',  '',     '["#DC1C2E"]', NULL, NULL),
    (false, 'palette', '',  '',     jsonb_build_array(jsonb_build_array(red)), NULL, NULL),
    (false, 'palette', '',  '',     jsonb_build_array(red, '{"name": "No code"}'::jsonb), NULL, NULL),
    (false, 'palette', '',  '',     '[{"hex": "#DC1C2E"}]', NULL, NULL),
    (false, 'palette', '',  '',     '[{"name": " ", "hex": "#DC1C2E"}]', NULL, NULL),
    (false, 'palette', '',  '',     '[{"name": 1, "hex": "#DC1C2E"}]', NULL, NULL),
    (false, 'palette', '',  '',     '[{"name": "Red", "hex": "#DC1"}]', NULL, NULL),
    (false, 'palette', '',  '',     '[{"name": "Red", "hex": "#DC1C2G"}]', NULL, NULL),
    (false, 'palette', '',  '',     '[{"name": "Red", "hex": "#DC1C2E\n"}]', NULL, NULL),
    (false, 'palette', '',  '',     '[{"name": "Red", "hex": "x\n#DC1C2E"}]', NULL, NULL),
    -- both dimensions or none, of a picture only
    (false, 'image',   'a', 'png',  '[]', 800, NULL),
    (false, 'image',   'a', 'png',  '[]', NULL, 600),
    (false, 'logo',    'a', 'png',  '[]', 0, 600),
    (false, 'report',  'a', 'docx', '[]', 800, 600),
    (false, 'palette', '',  '',     jsonb_build_array(red), 800, 600)
  ) v(wanted, category, path, type, colors, w, h) LOOP
    ASSERT pg_temp.accepts(r.category, r.path, r.type, r.colors, r.w, r.h) = r.wanted, format('wrong for %s', r);
  END LOOP;
END $$;
ROLLBACK;
