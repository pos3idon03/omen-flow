"""Reading a model's answer that is one JSON object: ``say``, for the person, and one key with what it has made."""

import json
from collections.abc import Callable, Iterable
from typing import Any, NamedTuple

from app.features.code_steps import json_in

MAX_ANSWER = 150_000  # characters


class Answer(NamedTuple):
    say: str = ""
    made: Any = None  # what the key holds. Not checked
    problem: str = ""  # why it is no answer at all


def read_answer(
    text: str, key: str, *, called: str = "", missing: str = "", marks: Iterable[str] = (), mend: Callable[[Any], Any] = lambda data: data,
) -> Answer:
    """Text without JSON is what the model says. JSON that is broken or cut off is not: nobody wants to read that.

    Real line breaks inside the texts of JSON are accepted, as small models write them. ``called`` is the key in a
    sentence, ``missing`` the problem when the object lacks it (without one it may), and ``marks`` are other keys
    that only JSON has in quotes. ``mend`` puts right how models write the object.
    """
    if len(text) > MAX_ANSWER:
        return Answer(problem=f"The answer is longer than {MAX_ANSWER} characters. Make it shorter.")
    data = json_in(text, strict=False)
    if data is None and (at := text.find("{")) >= 0:  # with words before or after it
        try:
            data, _ = json.JSONDecoder(strict=False).raw_decode(text[at:])
        except (ValueError, RecursionError):
            data = None
    data = mend(data)
    if isinstance(data, dict) and ("say" in data or key in data):
        if missing and key not in data:
            return Answer(problem=missing)
        made = data.get(key)
        said = data.get("say") if isinstance(data.get("say"), str) else ""
        if isinstance(made, str):
            made = json_in(made, default=made, strict=False) if made.strip() not in ("", "null") else None
        said = said.replace("\x00", "").strip()
        if made == [] and said:
            made = None
        return Answer(said, made) if said or made is not None else Answer(problem=f"The answer has neither say nor {called or key}.")
    if not text.strip():
        return Answer(problem="The answer is empty.")
    if text.lstrip().startswith(("{", "[", "```")) or any(f'"{word}"' in text for word in (key, *marks)):
        return Answer(problem=f"The answer is no valid JSON object with say and {key}.")
    return Answer(text.replace("\x00", "").strip())


def repair_text(problems: list[str]) -> str:
    listed = "\n".join(f"- {problem}" for problem in problems)
    return f"The app cannot use this answer:\n{listed}\nCorrect that, leave the rest as it is, and write the whole JSON object again."
