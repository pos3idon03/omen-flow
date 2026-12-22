"""The calls that ask LiteLLM itself, without a model of LangChain, have their line in the activity log too."""

from types import SimpleNamespace

import litellm
import pytest

from app.features.channels import ocr_extractor
from app.features.observability import activity_manager
from app.features.rag import citation_scorer, embedding_manager, rag_evaluator, synthetic_eval_data
from app.features.workflow import llm_provider
from app.utils.model_calls import NO_RUN, Caller, calls_of

WRITER = Caller("node", "Writer", "Writer", "agent", "t-1", "wf-1", "Mails")
SAMPLE = {"id": "c1", "text": "Text"}


@pytest.fixture
def lines(fake_db):
    def read() -> list[tuple]:
        return [
            (row["source"], row["thread_id"], row["model_name"], row["prompt_tokens"], row["completion_tokens"])
            for row in fake_db.rows("logger_activity")
        ]

    return read


@pytest.fixture(autouse=True)
def vendor(monkeypatch):
    """Answers each kind of call. ``down`` holds the models that fail."""
    asked = SimpleNamespace(text="{}", down=set())

    async def complete(*, model, **_):
        if model in asked.down:
            raise ConnectionError("down")
        return litellm.ModelResponse(
            choices=[{"message": {"role": "assistant", "content": asked.text}}],
            usage=litellm.Usage(prompt_tokens=50, completion_tokens=5, total_tokens=55, prompt_tokens_details={"cached_tokens": 20}),
        )

    async def embed(*, model, input, **_):  # noqa: A002
        if model in asked.down:
            raise ConnectionError("down")
        return litellm.EmbeddingResponse(
            data=[{"embedding": [0.1]} for _ in input], usage=litellm.Usage(prompt_tokens=7 * len(input), total_tokens=7 * len(input)),
        )

    async def draw(**_):
        return litellm.ImageResponse(
            data=[{"b64_json": "aa"}], usage=litellm.types.utils.ImageUsage(
                input_tokens=3, output_tokens=30, total_tokens=33, input_tokens_details={"image_tokens": 0, "text_tokens": 3},
            ),
        )

    for name, fake in {"acompletion": complete, "aembedding": embed, "aimage_generation": draw}.items():
        monkeypatch.setattr(litellm, name, fake)
    for module in (synthetic_eval_data, citation_scorer, rag_evaluator):
        monkeypatch.setattr(module, "acompletion", complete)
    monkeypatch.setattr(embedding_manager, "aembedding", embed)
    return asked


async def test_reading_a_picture_counts(vendor, lines, fake_db):
    vendor.text = "A CV"
    assert await ocr_extractor.extract_text_with_llm_vision(b"x", "cv.png", "openai/gpt-4o", "sk-x") == "A CV"
    assert lines() == [("document_reading", NO_RUN, "gpt-4o", 50, 5)]
    assert fake_db.rows("logger_activity")[0]["cached_prompt_tokens"] == 20


async def test_a_picture_in_a_run_belongs_to_whoever_reads_it(lines):
    with calls_of(WRITER):
        await ocr_extractor.extract_text_with_llm_vision(b"x", "cv.png", "openai/gpt-4o", "sk-x")
    assert lines() == [("node", "t-1", "gpt-4o", 50, 5)]


async def test_an_answer_that_is_of_no_use_was_paid_too(vendor, lines):
    vendor.text = "not JSON"
    assert await synthetic_eval_data._generate_one(SAMPLE, "easy", "openai/gpt-4o") is None
    assert await synthetic_eval_data._validate_one({"question": "q", "expected_answer": "a"}, SAMPLE, "openai/gpt-4o") is False
    assert len(lines()) == 2


@pytest.mark.parametrize("module", [citation_scorer, rag_evaluator])
async def test_only_the_model_that_answered_counts(module, vendor, lines, monkeypatch):
    async def primary(_name):
        return "openai/spare"

    monkeypatch.setattr(module, "get_system_llm_model_string", primary)
    vendor.down = {"openai/first"}
    await module._acompletion_with_fallback("openai/first", [])
    await module._acompletion_with_fallback("openai/gpt-4o", [])
    assert [line[2] for line in lines()] == ["spare", "gpt-4o"]


async def test_a_knowledge_evaluation_has_its_name(lines, monkeypatch):
    async def found(*_, **__):
        return {"fused_results": [], "vector_context": []}

    async def scores(questions, *_, **__):
        return [{} for _ in questions]

    for name, fake in {"hybrid_search": found, "vector_only_search": found, "ragas_score_batch": scores}.items():
        monkeypatch.setattr(rag_evaluator, name, fake)
    monkeypatch.setattr(rag_evaluator, "_build_eval_context", lambda *_: ("Context", {}))
    await rag_evaluator.evaluate_rag(
        "s", [{"question": "q", "expected_answer": "a"}], llm_model="openai/gpt-4o", embedding_model="openai/e",
    )
    assert [line[0] for line in lines()] == ["knowledge_evaluation"] * 4  # two answers, and how true each is


async def test_each_batch_of_embeddings_counts_under_a_name_of_its_own(lines, fake_db, monkeypatch):
    """Never under that of the agent: the embedding model would be shown as one of the agent."""
    monkeypatch.setattr(embedding_manager, "_BATCH_SIZE", 2)
    monkeypatch.setattr(embedding_manager, "_INTER_BATCH_DELAY_S", 0)
    with calls_of(WRITER):
        await embedding_manager.generate_embeddings(["a", "b", "c"], embedding_model="openai/small")
    await embedding_manager.get_query_embedding("a", embedding_model="openai/small")
    assert lines() == [
        ("embeddings", "t-1", "small", 14, 0), ("embeddings", "t-1", "small", 7, 0), ("embeddings", NO_RUN, "small", 7, 0),
    ]
    assert fake_db.rows("logger_activity")[0]["workflow_id"] == "wf-1"


async def test_the_tests_of_a_connection_count(lines):
    assert (await llm_provider.test_embedding_connection({"model": "openai/small"}))["status"] == "ok"
    assert (await llm_provider.test_image_generation_connection({"model": "openai/draws"}))["status"] == "ok"
    assert lines() == [("connection_test", NO_RUN, "small", 7, 0), ("connection_test", NO_RUN, "draws", 3, 30)]


async def test_a_call_that_fails_does_not_count(vendor, lines):
    vendor.down = {"openai/small", "openai/gpt-4o"}
    with pytest.raises(ConnectionError):
        await embedding_manager.get_query_embedding("a", embedding_model="openai/small")
    assert await ocr_extractor.extract_text_with_llm_vision(b"x", "cv.png", "openai/gpt-4o", "sk-x") is None
    assert lines() == []


def test_each_source_has_its_label():
    assert {"document_reading", "embeddings", "knowledge_evaluation"} <= set(activity_manager._OTHER_SOURCE_LABELS)
