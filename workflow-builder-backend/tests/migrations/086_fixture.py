"""Prints SQL: the texts of the changed built-in tools, before and now, and rows of public.tools in each state.

The migration holds only the md5 of the texts before. They come from the first commit, the only other version that was shipped (needs its history,
not a shallow clone). The texts now come from the JSON files. Once a later migration changes them again,
read them here from the commit of 086.

Another tool for 086: add it to TOOLS, and put what ``python3 086_fixture.py --rows`` prints between the
two marks of the migration.
"""

import hashlib
import json
import subprocess
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]
TOOLS = ("powerpoint_toolkit", "word_toolkit", "excel_toolkit", "pdf_toolkit")


def texts(raw: str) -> tuple[str, str, str]:
    tool = json.loads(raw)
    lines = tool.get("instructions") or tool["reference"] + tool["recipes"]  # joined as the seeder does
    return tool["description"], "\n".join(lines), tool["tool_type"]


def md5(text: str) -> str:
    return hashlib.md5(text.rstrip(" \t\r\n").encode()).hexdigest()  # as the migration compares it


def before_and_now(name: str) -> tuple[tuple[str, str, str], tuple[str, str, str]]:
    path = f"app/features/tools/instructions/{name}.json"
    before = subprocess.run(
        ["git", "-C", str(BACKEND), "show", f"6ad3242:./{path}"], check=True, capture_output=True, text=True, encoding="utf-8",
    ).stdout
    return texts(before), texts((BACKEND / path).read_text(encoding="utf-8"))


if "--rows" in sys.argv:
    rows = []
    for name in TOOLS:
        (old_d, old_i, _), (new_d, new_i, _) = before_and_now(name)
        assert "$t$" not in new_d + new_i, name
        rows.append(
            f"  ('{name}', '{md5(old_d)}', '{md5(old_i)}',\n$t${new_d}$t$,\n$t${new_i}$t$)"
        )
    print(",\n".join(rows))
    sys.exit()

print("CREATE TABLE public.texts_086 (source_tool text, old_d text, old_i text, old_type text, new_d text, new_i text);")
for name in TOOLS:
    before, now = before_and_now(name)
    print("INSERT INTO public.texts_086 VALUES (" + ", ".join(f"$q${v}$q$" for v in (name, *before, *now[:2])) + ");")

# The name of each row is its state; 086_assert.sql says what must become of it.
print("""
INSERT INTO public.tools (id, name, source_tool, url, api_key, tool_type, description, instructions)
SELECT gen_random_uuid(), r.state, r.source_tool, r.url, 'key', r.type, r.d, r.i
FROM public.texts_086, LATERAL (VALUES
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
CREATE TABLE public.before_086 AS SELECT * FROM public.tools;
""")
