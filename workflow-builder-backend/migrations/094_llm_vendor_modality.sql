-- What kind of model an LLM vendor entry is, and the price per image or second of one that is
-- not paid per token. An entry of before this gets the modality from the type of its LLM configs,
-- when all of them say the same, or else 'chat'. Its token prices stay.
--
-- Safe to repeat: the column starts without a value in the old rows, and only a row without one
-- is filled, so what a person has set since then stays.
-- deployment/scripts/schema_backend.sql holds the same statements.
-- Locks llm_vendors, a table of some dozens of rows, while it is filled and checked.
ALTER TABLE public.llm_vendors
    ADD COLUMN IF NOT EXISTS modality text
        CONSTRAINT llm_vendors_modality_check
        CHECK (modality IN ('chat', 'image', 'video', 'embedding', 'audio', 'ocr', 'decision')),
    ALTER COLUMN modality SET DEFAULT 'chat', -- for new rows only
    ADD COLUMN IF NOT EXISTS price_per_unit numeric(12, 6)
        CONSTRAINT llm_vendors_price_per_unit_check CHECK (price_per_unit >= 0);

WITH configs AS (
    SELECT lower(btrim(vendor_name)) AS vendor, lower(btrim(name)) AS model,
           CASE WHEN type = 'image_generation' THEN 'image'
                WHEN type IN ('video', 'embedding', 'audio', 'ocr', 'decision') THEN type
                ELSE 'chat' END AS modality
    FROM public.llm_configs
), entries AS (
    SELECT id, lower(btrim(vendor_name)) AS vendor, lower(btrim(model_name)) AS model
    FROM public.llm_vendors
    WHERE modality IS NULL
), found AS (
    SELECT e.id, CASE WHEN e.vendor = 'typesafe' THEN 'decision' -- it has no other models
                      WHEN count(DISTINCT c.modality) = 1 THEN min(c.modality) ELSE 'chat' END AS modality
    FROM entries e
    LEFT JOIN configs c ON c.vendor = e.vendor
        -- Either may be saved as "openai/gpt-4o".
        AND (c.model IN (e.model, e.vendor || '/' || e.model) OR e.model = c.vendor || '/' || c.model)
    GROUP BY e.id, e.vendor
)
UPDATE public.llm_vendors v SET modality = found.modality FROM found WHERE found.id = v.id;

ALTER TABLE public.llm_vendors ALTER COLUMN modality SET NOT NULL;

COMMENT ON COLUMN public.llm_vendors.modality IS
    'What the model makes. It decides which types an LLM config of this model can have.';
COMMENT ON COLUMN public.llm_vendors.price_per_unit IS
    'USD per image (modality image) or per second (video), for a vendor that publishes no price. NULL: not known. 0: free.';

NOTIFY pgrst, 'reload schema';
