"""Prints SQL: the instructions that 089 changes, before and after, and rows of public.tools in each state.

All come from the commit that shipped them (needs the history, not a shallow clone). With --releases it prints instead the
built-in tools as each release shipped them, and public.texts_now with the JSON files as they are.
"""

import json
import subprocess
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]
FOLDER = "app/features/tools/instructions"
BEFORE = {"searxng_search": "03278f1", "searxng_news_search": "03278f1", "powerpoint_toolkit": "035c96f"}  # 082 and 086


def git(*args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(BACKEND), *args], check=True, capture_output=True, text=True, encoding="utf-8",
    ).stdout


def texts(raw: str) -> tuple[str, str, str, str]:
    tool = json.loads(raw)
    lines = tool.get("instructions") or tool["reference"] + tool["recipes"]  # joined as the seeder does
    return tool["source_tool"], tool["tool_type"], tool["description"], "\n".join(lines)


def row(*values: str) -> str:
    return "(" + ", ".join(f"$q${v}$q$" for v in values) + ")"


if "--releases" in sys.argv:
    now = {path.name: texts(path.read_text(encoding="utf-8")) for path in sorted((BACKEND / FOLDER).glob("*.json"))}
    shipped = [
        (commit, *texts(git("show", f"{commit}:./{FOLDER}/{name}")))
        # what main held after each change of a text; -m lists the merges
        for commit in git("log", "--first-parent", "-m", "--format=%h", "origin/main", "--", FOLDER).split()
        for name in git("ls-tree", "--full-tree", "--name-only", f"{commit}:./{FOLDER}").split()
        # 078 deletes the first Yahoo tool, before the one of today is added: no database has its texts
        if name in now and not (commit.startswith("6ad3242") and name == "yahoo_finance_toolkit.json")
    ]
    print("CREATE TABLE public.texts_now (source_tool text, tool_type text, description text, instructions text);")
    print("INSERT INTO public.texts_now VALUES", ",\n".join(row(*t) for t in now.values()) + ";")
    print("INSERT INTO public.tools (id, name, source_tool, tool_type, description, instructions)")
    print("SELECT gen_random_uuid(), r.* FROM (VALUES", ",\n".join(row(*t) for t in shipped) + ") AS r;")
    sys.exit()

print("CREATE TABLE public.texts_089 (source_tool text, old_i text, new_i text);")
for name, commit in BEFORE.items():
    old, new = (texts(git("show", f"{c}:./{FOLDER}/{name}.json"))[3] for c in (commit, "70c219f"))
    print("INSERT INTO public.texts_089 VALUES " + row(name, old, new) + ";")

# The name of each row is its state; 089_assert.sql says what must become of it.
print("""
INSERT INTO public.tools (id, name, source_tool, url, tool_type, description, instructions)
SELECT gen_random_uuid(), r.state, r.source_tool, r.url, 'mcp', 'd', r.i
FROM public.texts_089 x, LATERAL (VALUES
  ('untouched',         x.source_tool,   '',   old_i),
  ('no url',            x.source_tool,   NULL, old_i),
  ('spaces at the end', x.source_tool,   '',   old_i || E' \\r\\n\\n'),
  ('edited',            x.source_tool,   '',   old_i || ' Only in Greek.'),
  ('emptied',           x.source_tool,   '',   ''),
  ('already new',       x.source_tool,   '',   new_i),
  ('custom',            x.source_tool,   'https://other.example/mcp', old_i),
  ('another',           'word_toolkit',  '',   old_i)
) AS r(state, source_tool, url, i);
CREATE TABLE public.before_089 AS SELECT * FROM public.tools;
""")
