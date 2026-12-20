"""Prints SQL: the instructions of the PDF tools of 086 and 090, and rows of public.tools in each state.

Those of 086 come from its commit (needs the history, not a shallow clone), and those after it from 090 itself.
tests/features/tools/test_tool_sources.py compares them with the JSON file.
"""

import json
import subprocess
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]
PATH = "app/features/tools/instructions/pdf_toolkit.json"


def text(raw: str) -> str:
    tool = json.loads(raw)
    return "\n".join(tool["reference"] + tool["recipes"])  # joined as the seeder does


old = text(subprocess.run(
    ["git", "-C", str(BACKEND), "show", f"035c96f:./{PATH}"], check=True, capture_output=True, text=True, encoding="utf-8",
).stdout)
new = (BACKEND / "migrations/090_pdf_tool_text.sql").read_text(encoding="utf-8").split("$t$")[1]

# The name of each row is its state; 090_assert.sql says what must become of it.
print(f"""
CREATE TABLE public.texts_090 AS SELECT $q${old}$q$::text AS old_i, $q${new}$q$::text AS new_i;
INSERT INTO public.tools (id, name, source_tool, url, tool_type, description, instructions)
SELECT gen_random_uuid(), r.state, r.source_tool, r.url, 'mcp', 'd', r.i
FROM public.texts_090, LATERAL (VALUES
  ('untouched',         'pdf_toolkit',  '',   old_i),
  ('no url',            'pdf_toolkit',  NULL, old_i),
  ('spaces at the end', 'pdf_toolkit',  '',   old_i || E' \\r\\n\\n'),
  ('edited',            'pdf_toolkit',  '',   old_i || ' Only in Greek.'),
  ('emptied',           'pdf_toolkit',  '',   ''),
  ('already new',       'pdf_toolkit',  '',   new_i),
  ('custom',            'pdf_toolkit',  'https://other.example/mcp', old_i),
  ('another',           'word_toolkit', '',   old_i)
) AS r(state, source_tool, url, i);
CREATE TABLE public.before_090 AS SELECT * FROM public.tools;
""")
