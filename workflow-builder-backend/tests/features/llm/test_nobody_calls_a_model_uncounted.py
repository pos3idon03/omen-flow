"""A call of LiteLLM itself is in no log by itself. Each one is inside ``counted_answer``, or here with the reason why not."""

import ast
from pathlib import Path

ROOT = Path(__file__).parents[3]
# With and without the "a" of the asynchronous ones.
CALLS = {
    "completion", "text_completion", "embedding", "transcription", "speech", "image_generation", "image_edit",
    "image_variation", "responses", "rerank", "moderation", "ocr",
}
CALLS |= {f"a{name}" for name in CALLS} | {"LiteLLM"}  # the last one is a model of LlamaIndex

ALLOWED = {
    "app/features/channels/voice_transcriber.py": "paid by the minute, and the log only has tokens",
    "app/features/rag/graph_extractor.py": "LlamaIndex asks the models of a knowledge graph, and says nothing of what it used",
    "app/utils/llm_compat/openai_image.py": "counts with ``count_call`` itself, for a reply that it makes",
}


def uncounted(source: str) -> list[str]:
    """The calls of LiteLLM in this code that are not inside ``counted_answer(...)``."""
    tree = ast.parse(source)
    names = {}  # as this file calls it -> as LiteLLM does
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and (node.module or "").split(".")[0] in ("litellm", "llama_index"):
            names |= {alias.asname or alias.name: alias.name for alias in node.names}
        elif isinstance(node, ast.Import):
            names |= {alias.asname or alias.name: alias.name for alias in node.names if alias.name == "litellm"}

    def called(node: ast.Call) -> str:
        if isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name):
            return node.func.attr if names.get(node.func.value.id) == "litellm" else ""
        return names.get(getattr(node.func, "id", ""), "")

    inside = {
        id(inner) for node in ast.walk(tree)
        if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "counted_answer" for inner in ast.walk(node)
    }
    return [
        name for node in ast.walk(tree)
        if isinstance(node, ast.Call) and (name := called(node)) in CALLS and id(node) not in inside
    ]


def test_every_direct_call_is_counted():
    found = {str(path.relative_to(ROOT)): uncounted(path.read_text()) for path in (ROOT / "app").rglob("*.py")}
    assert {path: calls for path, calls in found.items() if calls and path not in ALLOWED} == {}
    assert [path for path in ALLOWED if not found.get(path)] == [], "no longer needed here"


def test_what_is_found():
    assert uncounted("import litellm\nasync def f():\n    await litellm.acompletion()") == ["acompletion"]
    assert uncounted("import litellm as l\nl.embedding()") == ["embedding"]
    assert uncounted("from litellm import aembedding as e\ne()") == ["aembedding"]
    assert uncounted("def f():\n    from llama_index.llms.litellm import LiteLLM\n    LiteLLM()") == ["LiteLLM"]
    assert uncounted("import litellm\ncounted_answer('m', wait_for(litellm.aimage_generation(), 6))") == []
    assert uncounted("import litellm\nlitellm.get_model_info('m')\ncompletion()\nother.completion()") == []
