-- Rows for 092, applied before it.
\set ON_ERROR_STOP 1
INSERT INTO public.logger_activity
  (thread_id, event_type, prompt_tokens, completion_tokens, total_tokens, prompt_tokens_cost, completion_tokens_cost, total_cost)
VALUES ('092', 'llm', 1000, 200, 1200, 0.003, 0.004, 0.007);
INSERT INTO public.llm_vendors (vendor_name, model_name, input_cost_per_million_tokens, output_cost_per_million_tokens)
VALUES ('092', 'old', 3, 15);
