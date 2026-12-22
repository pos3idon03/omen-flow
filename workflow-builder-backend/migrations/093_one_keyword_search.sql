-- Keyword search in documents: one version of the function, and any word is enough.
--
-- 1. 072 added an argument with CREATE OR REPLACE, which made a second function next to the
--    one of 021: PostgREST could not choose between them (300, PGRST203), so every search
--    failed. To change the arguments of a function, DROP the old one in the same migration.
-- 2. It asked for chunks with every word of the text. Agents send a whole request, so there
--    were none. Now one word is enough. ts_rank adds up the words found, and a repeated word
--    counts for less than two words.
--
-- Safe to repeat. No CASCADE: it stops if something came to depend on the old version.
-- deployment/scripts/schema_backend.sql holds the same statements.
DROP FUNCTION IF EXISTS public.keyword_search_rag_embeddings(text, integer, uuid);

CREATE OR REPLACE FUNCTION public.keyword_search_rag_embeddings(
    query_text TEXT,
    match_count INT DEFAULT 10,
    filter_store_id UUID DEFAULT NULL,
    filter_thread_id TEXT DEFAULT NULL
)
RETURNS TABLE (
    id UUID,
    chunk_text TEXT,
    chunk_index INT,
    metadata JSONB,
    rank FLOAT
)
LANGUAGE plpgsql
AS $$
DECLARE
    any_word tsquery;  -- NULL without words, which matches nothing
BEGIN
    -- The cast to text quotes a word as tsquery reads it. Of a long text, the 100 distinct words
    -- nearest to its start or end, where the question stands: the time grows with their number.
    SELECT string_agg(array_to_tsvector(ARRAY[w.lexeme])::text, ' | ')::tsquery INTO any_word
    FROM (
        SELECT l.lexeme
        FROM unnest(to_tsvector('english', query_text)) l
        ORDER BY LEAST(l.positions[1],
                       max(l.positions[cardinality(l.positions)]) OVER () - l.positions[cardinality(l.positions)])
        LIMIT 100
    ) w;

    RETURN QUERY
    SELECT
        e.id,
        e.chunk_text,
        e.chunk_index,
        e.metadata,
        ts_rank(e.chunk_tsv, any_word)::FLOAT AS rank
    FROM public.rag_embeddings e
    WHERE
        (filter_store_id IS NULL OR e.rag_store_id = filter_store_id)
        AND (filter_thread_id IS NULL OR e.thread_id = filter_thread_id)
        AND e.chunk_tsv @@ any_word
    ORDER BY rank DESC, e.id
    LIMIT match_count;
END;
$$;

NOTIFY pgrst, 'reload schema';
