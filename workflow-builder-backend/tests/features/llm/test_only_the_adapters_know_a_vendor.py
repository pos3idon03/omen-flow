"""What depends on the vendor of a model is in ``app/utils/llm_compat``, so that a new vendor changes nothing elsewhere.

Only single words are checked. A text with a space in it is taken for a sentence about a vendor, so code that compares with
such a text is not found.
"""

import ast
import re
from pathlib import Path

import pytest

from app.features.llm_vendor.vendor_manager import KNOWN_LITELLM_PROVIDERS

ROOT = Path(__file__).parents[3]
ADAPTERS = "app/utils/llm_compat/"

VENDORS = KNOWN_LITELLM_PROVIDERS | {
    "chatgpt", "claude", "dall-e", "gemma", "genai", "gigachat", "google", "gpt", "grok", "imagen", "langchain_google_genai",
    "langchain_google_vertexai", "llama", "mistralai", "mixtral", "qwen", "text-embedding", "vertex", "vertexai", "whisper",
}
_WORD = re.compile(rf"(?<![a-z])(?:{'|'.join(sorted(map(re.escape, VENDORS), key=len, reverse=True))})(?![a-z])")
_SDK = re.compile(
    r"(?:openai|anthropic|cohere|groq|ollama|mistralai|vertexai|google\.(?:genai|generativeai|cloud\.aiplatform)"
    r"|langchain_(?:google\w*|openai|anthropic|mistralai|ollama|groq|cohere|aws))(?=\.|$)",
)
# The documentation of an API shows names of models.
_SHOWN = {"description", "example", "examples", "json_schema_extra"}

ANY = None  # a list of vendors, which may grow
# Who may name a vendor, why, and which ones.
ALLOWED: dict[str, tuple[str, set[str] | None]] = {
    "app/features/llm_vendor/vendor_manager.py": ("the vendors to choose from, and how their names are mistyped", ANY),
    "app/features/llm_vendor/pricing_manager.py": ("how the list of prices names the vendors", ANY),
    "app/features/llm_vendor/openrouter_prices.py": ("OpenRouter publishes its own prices", {"openrouter"}),
    "app/features/workflow/llm_provider.py": (
        "security: who gets a credential of this server; and the test of an OCR model, which only Mistral has",
        {"databricks", "gigachat", "watsonx", "mistral", "mistralai"},
    ),
    "app/features/channels/ocr_extractor.py": ("the address of Mistral for OCR, which LiteLLM does not know", {"mistral"}),
    "app/features/channels/voice_transcriber.py": ("the default model for voice messages", {"whisper"}),
    "app/features/rag/graph_extractor.py": ("an own Ollama server does little at once, and says whether it is up", {"ollama"}),
    "app/utils/config.py": ("the model and the server that come with the installation", {"ollama", "llama"}),
    "app/utils/logger.py": ("the names of loggers of libraries", {"langchain_google_genai", "langchain_google_vertexai"}),
    "app/utils/model_errors.py": ("the libraries whose errors are explained, whoever was asked", {"openai", "google", "genai"}),
    "app/features/agents/tool_catalogue.py": ("Google Maps is a tool", {"google"}),
    "app/features/simulator/mock_tool_provider.py": ("Google Maps is a tool", {"google"}),
    "app/features/tools/connected_apps/catalogue.py": ("a right in Gmail is an address of Google", {"google"}),
    "app/features/tools/loaders/google_maps.py": ("Google Maps is a tool", {"google"}),
    "app/features/workflow/live_status.py": ("Google Maps is a tool", {"google"}),
    "app/features/workflow/tool_relevance.py": ("Google Maps is a tool", {"google"}),
    "app/utils/tool_classifier.py": ("Google Maps is a tool", {"google"}),
}


def vendors_in(source: str) -> set[str]:
    """The vendors that this code names in a text or imports a library of. Comments, docstrings and sentences do not count."""
    tree = ast.parse(source)
    nodes = list(ast.walk(tree))
    left_out = {id(node.value) for node in nodes if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant)}
    for node in nodes:
        if isinstance(node, ast.keyword) and node.arg in _SHOWN:
            left_out.update(map(id, ast.walk(node)))
    found: set[str] = set()
    for node in nodes:
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in left_out:
            if not re.search(r"\s", node.value.strip()):
                found.update(_WORD.findall(node.value.lower()))
        elif isinstance(node, ast.Import):
            found.update(sdk.group() for name in node.names if (sdk := _SDK.match(name.name)))
        elif isinstance(node, ast.ImportFrom) and not node.level:
            found.update(sdk.group() for name in node.names if (sdk := _SDK.match(f"{node.module}.{name.name}")))
    return found


def complaints(named: dict[str, set[str]], allowed: dict) -> list[str]:
    """What is wrong with who names which vendor: one that is not allowed, and a permission that nobody needs."""
    wrong = []
    for path in sorted(named.keys() | allowed.keys()):
        words, (_, may) = named.get(path, set()), allowed.get(path, ("", set()))
        if extra := (set() if may is ANY else words - may):
            wrong.append(f"{path} names {sorted(extra)}: what depends on a vendor belongs to its adapter in {ADAPTERS}")
        if path in allowed and (unused := not words if may is ANY else may - words):
            wrong.append(f"{path} no longer names {'a vendor' if unused is True else sorted(unused)}: take it out of ALLOWED")
    return wrong


def test_no_other_code_names_a_vendor():
    files = {str(path.relative_to(ROOT)): path for path in (ROOT / "app").rglob("*.py")}
    assert len(files) > 100
    named = {name: vendors_in(path.read_text()) for name, path in files.items() if not name.startswith(ADAPTERS)}
    assert complaints({name: words for name, words in named.items() if words}, ALLOWED) == []


@pytest.mark.parametrize("code", [
    'if vendor == "gemini": pass', 'ok = vendor in ("", "openai")', 'if name.lower().startswith("gpt-"): pass',
    'if "gemini-2.5" in name: pass', 'model = f"openai/{name}"', 'match vendor:\n    case "anthropic": pass',
    'PROVIDERS = {"vertex_ai": 1}', 'importlib.import_module("openai")', "import openai", "import anthropic.types",
    "from google import genai", "def f():\n    from google.genai.types import Tool", "from langchain_openai import ChatOpenAI",
])
def test_such_code_is_found(code):
    words = vendors_in(code)
    assert words and complaints({"app/new.py": words}, {}) != []
    assert complaints({"app/new.py": words}, {"app/new.py": ("why", {"groq"})}) != [], "another one is allowed there"
    assert complaints({"app/new.py": words}, {"app/new.py": ("why", words)}) == []


@pytest.mark.parametrize("code", [
    '"""Also for gemini."""', '# gemini', 'def f():\n    """openai"""', 'name: str = Field(examples=["gpt-4o"])',
    'raise ValueError("Vertex AI takes no address")', 'import json', 'from app.google import maps', 'x = "gptx"',
])
def test_a_text_about_a_vendor_is_no_such_code(code):
    assert vendors_in(code) == set()


@pytest.mark.parametrize("may", [{"openai"}, ANY])
def test_a_permission_that_is_no_longer_needed_is_found(may):
    assert complaints({}, {"app/old.py": ("why", may)}) != []
