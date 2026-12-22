-- Assertions after 093, on the rows of 093_fixture.sql. Changes nothing.
\set ON_ERROR_STOP 1
DO $$
DECLARE
  a constant uuid := '00000000-0000-0000-0000-00000000093a';
  b constant uuid := '00000000-0000-0000-0000-00000000093b';
  question constant text := 'Hello, could you please check in our documents how many days it takes until the refunds of cancelled flights are paid?';
  other_words constant text := (SELECT string_agg('filler' || i, ' ') FROM generate_series(1, 800) i);
  odd text;
BEGIN
  ASSERT (SELECT array_agg(oid::regprocedure::text) FROM pg_proc WHERE proname = 'keyword_search_rag_embeddings')
       = ARRAY['keyword_search_rag_embeddings(text,integer,uuid,text)'], 'one version expected, the one with the thread';
  ASSERT has_function_privilege('service_role', 'public.keyword_search_rag_embeddings(text,integer,uuid,text)', 'EXECUTE'),
         'service_role may not call it';

  -- As vector_dal.keyword_search calls it: no thread, so every thread of the store, best first.
  ASSERT (SELECT array_agg(chunk_index ORDER BY chunk_index) FROM public.keyword_search_rag_embeddings(
            query_text => 'invoice', match_count => 10, filter_store_id => a)) = ARRAY[1, 2, 4], 'the store';
  ASSERT (SELECT array_agg(chunk_index) FROM public.keyword_search_rag_embeddings(
            query_text => 'invoice', match_count => 1, filter_store_id => a)) = ARRAY[2], 'best first, up to match_count';
  ASSERT (SELECT array_agg(chunk_index) FROM public.keyword_search_rag_embeddings(
            query_text => 'invoice', filter_store_id => a, filter_thread_id => 't1')) = ARRAY[2], 'the thread';
  ASSERT (SELECT count(*) FROM public.keyword_search_rag_embeddings('invoice')) = 4, 'only the text';

  -- Any word is enough. 6 has five of them, 8 two, 7 one that it repeats, 1 one.
  ASSERT (SELECT array_agg(chunk_index) FROM public.keyword_search_rag_embeddings(
            query_text => question, filter_store_id => a)) = ARRAY[6, 8, 7, 1], 'a sentence';
  ASSERT (SELECT array_agg(chunk_index) FROM public.keyword_search_rag_embeddings(
            query_text => question, filter_store_id => a, filter_thread_id => 't1')) = ARRAY[6, 7], 'a sentence in a thread';
  ASSERT (SELECT array_agg(chunk_index) FROM public.keyword_search_rag_embeddings(
            query_text => question, filter_store_id => b)) = ARRAY[9], 'a sentence in the other store';
  -- More words than it looks for: the question counts at either end.
  ASSERT (SELECT array_agg(chunk_index) FROM public.keyword_search_rag_embeddings(
            query_text => question || ' ' || other_words, filter_store_id => a, match_count => 1)) = ARRAY[6], 'question first';
  ASSERT (SELECT array_agg(chunk_index) FROM public.keyword_search_rag_embeddings(
            query_text => other_words || ' ' || question, filter_store_id => a, match_count => 1)) = ARRAY[6], 'question last';

  FOREACH odd IN ARRAY ARRAY['', '   ', 'the and of', $q$' & | ! ( ) : * <-> \ :* "$q$, NULL] LOOP
    ASSERT NOT EXISTS (SELECT FROM public.keyword_search_rag_embeddings(odd)), format('rows for %L', odd);
  END LOOP;
  -- Only words count, no operators: !flights would leave out 6, a & would ask for both.
  FOREACH odd IN ARRAY ARRAY[$q$!flights & zebra$q$, $q$'flights' | (zebra:* <-> "x\y$q$, $q$C:\o'neil\'flights'::tsquery; --$q$,
                             $q$/usr/o'neil/a\b https://x.eu/a?b='c'&d=\ flights$q$] LOOP
    ASSERT EXISTS (SELECT FROM public.keyword_search_rag_embeddings(odd, 10, a) WHERE chunk_index = 6), format('no rows for %L', odd);
  END LOOP;
END $$;
