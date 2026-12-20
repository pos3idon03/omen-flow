"""Prints SQL: the instructions of the Excel tools of 086 and of 088, and rows of public.tools in each state.

Both come from the commit of their migration (needs the history, not a shallow clone), so a later change breaks nothing here.
"""

import json
import subprocess
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]
PATH = "app/features/tools/instructions/excel_toolkit.json"


def text(raw: str) -> str:
    tool = json.loads(raw)
    return "\n".join(tool["reference"] + tool["recipes"])  # joined as the seeder does


old, new = (text(subprocess.run(
    ["git", "-C", str(BACKEND), "show", f"{commit}:./{PATH}"], check=True, capture_output=True, text=True, encoding="utf-8",
).stdout) for commit in ("035c96f", "4e8b945"))

# The name of each row is its state; 088_assert.sql says what must become of it.
print(f"""
CREATE TABLE public.texts_088 AS SELECT $q${old}$q$::text AS old_i, $q${new}$q$::text AS new_i;
INSERT INTO public.tools (id, name, source_tool, url, tool_type, description, instructions)
SELECT gen_random_uuid(), r.state, r.source_tool, r.url, 'mcp', 'd', r.i
FROM public.texts_088, LATERAL (VALUES
  ('untouched',         'excel_toolkit', '',   old_i),
  ('no url',            'excel_toolkit', NULL, old_i),
  ('spaces at the end', 'excel_toolkit', '',   old_i || E' \\r\\n\\n'),
  ('edited',            'excel_toolkit', '',   old_i || ' Only in Greek.'),
  ('emptied',           'excel_toolkit', '',   ''),
  ('already new',       'excel_toolkit', '',   new_i),
  ('custom',            'excel_toolkit', 'https://other.example/mcp', old_i),
  ('another',           'word_toolkit',  '',   old_i)
) AS r(state, source_tool, url, i);
CREATE TABLE public.before_088 AS SELECT * FROM public.tools;
""")
