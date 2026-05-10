-- Remove fixed 1536-dimension constraint so any embedding model can be used.
-- Vector indexes (ivfflat, hnsw) require fixed dimensions, so we drop the
-- index entirely. Similarity search is handled by the match_rag_embeddings
-- RPC function or the Python fallback in vector_dal.py.

ALTER TABLE rag_embeddings ALTER COLUMN embedding TYPE vector;

DROP INDEX IF EXISTS rag_embeddings_cosine_idx;
