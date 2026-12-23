-- Rows for 094, applied before it. The cost of each entry is its number, to see that it stays.
\set ON_ERROR_STOP 1
INSERT INTO public.llm_vendors (vendor_name, model_name, input_cost_per_million_tokens, output_cost_per_million_tokens)
VALUES ('openrouter', 'maker/image', 1, 1),
       ('openrouter', 'maker/video', 2, 2),
       ('openai', 'embedding', 3, 3),
       ('openai', 'audio', 4, 4),
       ('mistral', 'ocr', 5, 5),
       ('openai', 'decision', 6, 6),
       ('openai', 'chat', 7, 7),            -- two chat types: they agree
       ('openai', 'disagree', 8, 8),        -- image and chat
       ('openai', 'disagree-media', 9, 9),  -- image and video
       ('openai', 'agree-twice', 10, 10),
       ('openai', 'no-config', 11, 11),
       ('gemini', 'other-vendor', 12, 12),  -- only openai has a config of this name
       ('openai', 'openai/prefix-here', 13, 13),
       ('openai', 'prefix-there', 14, 14),
       ('openrouter', 'image', 15, 15),     -- "maker/image" is another model
       ('typesafe', 'jev-latest', 16, 16);  -- decides, also without a config
INSERT INTO public.llm_configs (id, vendor_name, name, type)
SELECT gen_random_uuid(), c.* FROM (VALUES
    ('openrouter', 'maker/image', 'image_generation'),
    ('OpenRouter', ' Maker/Video', 'video'), -- as typed, not in small letters
    ('openai', 'embedding', 'embedding'),
    ('openai', 'audio', 'audio'),
    ('mistral', 'ocr', 'ocr'),
    ('openai', 'decision', 'decision'),
    ('openai', 'chat', 'read_only'),
    ('openai', 'chat', 'vision'),
    ('openai', 'disagree', 'image_generation'),
    ('openai', 'disagree', 'action'),
    ('openai', 'disagree-media', 'image_generation'),
    ('openai', 'disagree-media', 'video'),
    ('openai', 'agree-twice', 'image_generation'),
    ('openai', 'agree-twice', 'image_generation'),
    ('openai', 'other-vendor', 'video'),
    ('openai', 'prefix-here', 'image_generation'),
    ('openai', 'openai/prefix-there', 'embedding')) c;
