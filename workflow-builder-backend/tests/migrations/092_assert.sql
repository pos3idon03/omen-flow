-- Assertions after 092, on the rows of 092_fixture.sql. Leaves nothing behind.
\set ON_ERROR_STOP 1
DO $$
BEGIN
  ASSERT (SELECT data_type = 'integer' AND is_nullable = 'NO' AND column_default = '0'
          FROM information_schema.columns WHERE table_schema = 'public'
            AND table_name = 'logger_activity' AND column_name = 'cached_prompt_tokens'), 'cached_prompt_tokens';
  ASSERT (SELECT data_type = 'numeric' AND numeric_precision = 12 AND numeric_scale = 6
             AND is_nullable = 'YES' AND column_default IS NULL
          FROM information_schema.columns WHERE table_schema = 'public'
            AND table_name = 'llm_vendors' AND column_name = 'cached_input_cost_per_million_tokens'), 'cached price';
  ASSERT (SELECT count(*) FROM pg_constraint WHERE contype = 'c' AND pg_get_constraintdef(oid) LIKE '%cached_%'
            AND conrelid IN ('public.logger_activity'::regclass, 'public.llm_vendors'::regclass)) = 2,
         'one CHECK per column expected';
  ASSERT (SELECT count(*) FROM pg_description d JOIN pg_attribute a ON a.attrelid = d.objoid AND a.attnum = d.objsubid
          WHERE d.classoid = 'pg_class'::regclass
            AND a.attname IN ('cached_prompt_tokens', 'cached_input_cost_per_million_tokens')) = 2, 'column comments';

  ASSERT (SELECT (prompt_tokens, completion_tokens, total_tokens, prompt_tokens_cost, completion_tokens_cost, total_cost)
               = (1000, 200, 1200, 0.003, 0.004, 0.007) AND cached_prompt_tokens = 0
          FROM public.logger_activity WHERE thread_id = '092'), 'old activity changed';
  ASSERT (SELECT (input_cost_per_million_tokens, output_cost_per_million_tokens) = (3, 15)
             AND cached_input_cost_per_million_tokens IS NULL
          FROM public.llm_vendors WHERE vendor_name = '092'), 'old vendor changed';

  BEGIN
    UPDATE public.logger_activity SET cached_prompt_tokens = -1 WHERE thread_id = '092';
    RAISE EXCEPTION 'negative tokens were taken';
  EXCEPTION WHEN check_violation THEN NULL;
  END;
  BEGIN
    UPDATE public.llm_vendors SET cached_input_cost_per_million_tokens = -0.1 WHERE vendor_name = '092';
    RAISE EXCEPTION 'a negative price was taken';
  EXCEPTION WHEN check_violation THEN NULL;
  END;
END $$;
