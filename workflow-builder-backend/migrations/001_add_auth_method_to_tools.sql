-- Add auth_method column to tools table
-- Values: 'none', 'bearer', 'api_key_query'
-- NULL is treated as 'api_key_query' for backward compatibility with existing rows
ALTER TABLE tools ADD COLUMN IF NOT EXISTS auth_method text;
