"""A reply that holds the call of a tool as plain text, in the marks of a model's own format, as DeepSeek sometimes gives it.

The provider did not understand it, so nothing was called. It is no answer, and it is never read as a call either: a page
that the model has read can hold such a text. Whoever asked the model asks again.
"""

import re
from typing import Any

from app.utils.llm_content import extract_text_content

MOST_ATTEMPTS = 3  # how often a model is asked while it answers so
MAKE_A_REAL_CALL = (
    "SYSTEM: Your previous response held the call of a tool as plain text. It was not run, and nobody has read it. "
    "Make the same call again as a real tool call, through the function calling of this API. If you need no tool, answer "
    "in normal text."
)
ANSWER_IN_TEXT = (
    "SYSTEM: Your previous response held the call of a tool as plain text. It was not run, and there are no tools in this "
    "step. Give the final answer now, in normal text, from what is above."
)
_FENCED = re.compile(r"^[ \t]*(```|~~~).*?(?:^[ \t]*\1|\Z)", re.MULTILINE | re.DOTALL)
# Only with what follows such a mark in a call: a person may ask about the mark itself.
_CALL = re.compile(
    r"""^[ \t]*(?:
      <｜DSML｜\s*(?:\w*calls\s*>|invoke\s+name=)
    | <｜tool▁calls?▁begin｜>
    | <\|tool_calls?(?:_section)?_begin\|>
    | <tool_call>\s*(?:\{\s*"name"\s*:\s*"|<function=|[\w.-]+\s*<arg_key>)
    )""",
    re.MULTILINE | re.VERBOSE,
)


def is_written_call(content: Any) -> bool:
    """Whether this content of a reply is, or holds, such a call. One in a block of code is an example for a reader."""
    return bool(_CALL.search(_FENCED.sub("", extract_text_content(content))))
