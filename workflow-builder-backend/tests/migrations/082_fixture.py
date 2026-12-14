"""Prints SQL: the texts of the changed built-in tools, before and now, and rows of public.tools in each state.

The texts before come from the first commit, the only other version that was shipped (needs its history,
not a shallow clone). The texts now come from the JSON files. Once a later migration changes them again,
read them here from the commit of 082.
"""

import json
import subprocess
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]
TOOLS = (
    "searxng_search", "searxng_news_search", "searxng_academic_search", "searxng_image_search",
    "searxng_discussion_search",
)


def texts(raw: str) -> tuple[str, str, str]:
    tool = json.loads(raw)
    return tool["description"], "\n".join(tool["instructions"]), tool["tool_type"]  # joined as the seeder does


print("CREATE TABLE public.texts_082 (source_tool text, old_d text, old_i text, old_type text, new_d text, new_i text);")
for name in TOOLS:
    path = f"app/features/tools/instructions/{name}.json"
    before = subprocess.run(
        ["git", "-C", str(BACKEND), "show", f"6ad3242:./{path}"], check=True, capture_output=True, text=True, encoding="utf-8",
    ).stdout
    values = (name, *texts(before), *texts((BACKEND / path).read_text(encoding="utf-8"))[:2])
    print("INSERT INTO public.texts_082 VALUES (" + ", ".join(f"$q${v}$q$" for v in values) + ");")

# The name of each row is its state; 082_assert.sql says what must become of it.
print("""
INSERT INTO public.tools (id, name, source_tool, url, api_key, tool_type, description, instructions)
SELECT gen_random_uuid(), r.state, r.source_tool, r.url, 'key', r.type, r.d, r.i
FROM public.texts_082, LATERAL (VALUES
  ('untouched',           source_tool, '',   old_type, old_d,            old_i),
  ('no url',              source_tool, NULL, old_type, old_d,            old_i),
  ('spaces at the end',   source_tool, '',   old_type, old_d || ' ',     old_i || E' \\r\\n\\n'),
  ('edited',              source_tool, '',   old_type, 'My text',        old_i || ' Only in Greek.'),
  ('edited description',  source_tool, '',   old_type, 'My text',        old_i),
  ('edited instructions', source_tool, '',   old_type, old_d,            'My text'),
  ('emptied',             source_tool, '',   old_type, '',               ''),
  ('already new',         source_tool, '',   old_type, new_d,            new_i),
  ('custom',              source_tool, 'https://other.example/mcp', 'mcp', old_d, old_i),
  ('custom, no source',   NULL,        'https://other.example/mcp', 'mcp', old_d, old_i)
) AS r(state, source_tool, url, type, d, i);
INSERT INTO public.tools (id, name, source_tool, url, tool_type, description)
VALUES (gen_random_uuid(), 'another', 'google_search', '', 'library', 'x');
CREATE TABLE public.before_082 AS SELECT * FROM public.tools;
""")
