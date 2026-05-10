-- Increase file_type column length to accommodate long MIME types
-- e.g. "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" (71 chars)
ALTER TABLE rag_documents
    ALTER COLUMN file_type TYPE VARCHAR(255);
