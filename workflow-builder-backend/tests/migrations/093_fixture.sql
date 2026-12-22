-- Chunks for 093: two stores, two threads. Applied before it, with or without the column thread_id.
\set ON_ERROR_STOP 1
INSERT INTO public.rag_stores (id, name) VALUES
  ('00000000-0000-0000-0000-00000000093a', '093 a'), ('00000000-0000-0000-0000-00000000093b', '093 b');
ALTER TABLE public.rag_embeddings ADD COLUMN IF NOT EXISTS thread_id text;
INSERT INTO public.rag_embeddings (rag_store_id, chunk_index, chunk_text, thread_id) VALUES
  ('00000000-0000-0000-0000-00000000093a', 1, 'one invoice among many other words about the office', NULL),
  ('00000000-0000-0000-0000-00000000093a', 2, 'invoice, invoice and invoice', 't1'),
  ('00000000-0000-0000-0000-00000000093a', 3, 'nothing of interest', 't1'),
  ('00000000-0000-0000-0000-00000000093a', 4, 'an invoice, and an invoice of another thread', 't2'),
  ('00000000-0000-0000-0000-00000000093b', 5, 'an invoice in another store', 't1'),
  ('00000000-0000-0000-0000-00000000093a', 6, 'Refunds for cancelled flights are paid within fourteen days', 't1'),
  ('00000000-0000-0000-0000-00000000093a', 7, 'flights flights flights flights flights flights', 't1'),
  ('00000000-0000-0000-0000-00000000093a', 8, 'a refund for a flight, in another thread', 't2'),
  ('00000000-0000-0000-0000-00000000093b', 9, 'Refunds for cancelled flights are paid within fourteen days', 't1');
