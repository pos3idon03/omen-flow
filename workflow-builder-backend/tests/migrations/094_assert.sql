-- Assertions after 094, on the rows of 094_fixture.sql. Leaves nothing behind.
\set ON_ERROR_STOP 1
DO $$
DECLARE
  wrong text;
  bad text;
BEGIN
  ASSERT (SELECT data_type = 'text' AND is_nullable = 'NO' AND column_default = '''chat''::text'
          FROM information_schema.columns WHERE table_schema = 'public'
            AND table_name = 'llm_vendors' AND column_name = 'modality'), 'modality';
  ASSERT (SELECT data_type = 'numeric' AND numeric_precision = 12 AND numeric_scale = 6
             AND is_nullable = 'YES' AND column_default IS NULL
          FROM information_schema.columns WHERE table_schema = 'public'
            AND table_name = 'llm_vendors' AND column_name = 'price_per_unit'), 'price_per_unit';
  ASSERT (SELECT count(*) FROM pg_constraint WHERE conrelid = 'public.llm_vendors'::regclass AND contype = 'c'
            AND conname IN ('llm_vendors_modality_check', 'llm_vendors_price_per_unit_check')) = 2, 'CHECKs';
  ASSERT (SELECT count(*) FROM pg_attribute WHERE attrelid = 'public.llm_vendors'::regclass
            AND attname IN ('modality', 'price_per_unit') AND col_description(attrelid, attnum) IS NOT NULL) = 2, 'comments';

  SELECT string_agg(format('%s: %s, not %s', e.model, v.modality, e.modality), '; ') INTO wrong
  FROM (VALUES
      (1, 'maker/image', 'image'), (2, 'maker/video', 'video'), (3, 'embedding', 'embedding'), (4, 'audio', 'audio'),
      (5, 'ocr', 'ocr'), (6, 'decision', 'decision'), (7, 'chat', 'chat'), (8, 'disagree', 'chat'),
      (9, 'disagree-media', 'chat'), (10, 'agree-twice', 'image'), (11, 'no-config', 'chat'), (12, 'other-vendor', 'chat'),
      (13, 'openai/prefix-here', 'image'), (14, 'prefix-there', 'embedding'), (15, 'image', 'chat'), (16, 'jev-latest', 'decision')) e (cost, model, modality)
  LEFT JOIN public.llm_vendors v ON v.model_name = e.model
  WHERE (v.modality, v.input_cost_per_million_tokens, v.output_cost_per_million_tokens, v.price_per_unit)
        IS DISTINCT FROM (e.modality, e.cost, e.cost, NULL::numeric);
  ASSERT wrong IS NULL, wrong;

  FOREACH bad IN ARRAY ARRAY['modality = ''picture''', 'modality = ''Image''', 'price_per_unit = -0.01'] LOOP
    BEGIN
      EXECUTE 'UPDATE public.llm_vendors SET ' || bad || ' WHERE model_name = ''maker/image''';
      RAISE EXCEPTION 'taken: %', bad;
    EXCEPTION WHEN check_violation THEN NULL;
    END;
  END LOOP;
  BEGIN
    UPDATE public.llm_vendors SET modality = NULL WHERE model_name = 'maker/image';
    RAISE EXCEPTION 'taken: no modality';
  EXCEPTION WHEN not_null_violation THEN NULL;
  END;
END $$;
