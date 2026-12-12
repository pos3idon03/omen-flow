"""Every pattern that reads a text of a person or a model ends at once, and still finds what it is for."""

from itertools import accumulate

import pytest
from langchain_core.messages import AIMessage, ToolMessage

from app.features.channels import slack_events
from app.features.workflow.workflows_liaison_internal.liaison_llm import parse_liaison_response
from app.graph.nodes import code_exec_agent, document_ingestion_node, evaluator_node, sequential_evaluator_node
from app.graph.nodes.agent_node import solo_loop, validation
from app.utils import agent_summary, image_upload, url_preservation
from tests.features.workflow.test_unfinished_runs import LONG, quick

SIGNED = ("https://", "a.co", "/storage/v1/object/sign/", "b")
LINK = ("[", "a", "](", *SIGNED, ")")
GEMINI = ("[", "a", "](", "https://generativelanguage.googleapis.com/", "b", ")")
FILE = ("shared_filename:", " ", "a.pdf", ", ", "uri:")
STORED = {"b.pdf": "https://a.co/storage/v1/object/sign/b.pdf?token=c"}
TEXT = ("[", "PDF content", " ", "-", " a", "]:\n", "b", "\n[")


def said(read):
    return lambda text: read(AIMessage(content=text))


def spoken_to(text: str):
    return slack_events.interpret(
        {"type": "message", "channel_type": "im", "channel": "D1", "ts": "1.1", "user": "U2", "text": text}, "U1",
    )


def created(text: str):
    return solo_loop._extract_created_filename([ToolMessage(content=text, name="excel_create_workbook", tool_call_id="1")])


READERS = {  # what reads the text, and a text it is for, in its parts
    "uploaded image": (said(solo_loop._has_real_uploaded_image), ("!", *LINK)),
    "image of an agent": (validation._is_image_generation_output, ("!", *LINK)),
    "image in the evaluator": (evaluator_node._is_image_generation_output, ("!", *LINK)),
    "image in a sequence": (sequential_evaluator_node._is_image_output, ("!", *LINK)),
    "image line": (validation._GENERATED_IMAGE_URL_LINE_RE.search, ("Generated Image URL:", " ", "https://", "a")),
    "thinking": (validation._GEMINI_ARTIFACT_RE.search, ("{'type':", " ", "'thinking',", " ", "'thinking':", " ", "a", "}")),
    "image to keep": (lambda text: list(image_upload.MARKDOWN_IMAGE_RE.finditer(text)), ("!", *LINK)),
    "made up file": (solo_loop._FABRICATED_FILE_LINK_RE.search, GEMINI),
    "made up link": (image_upload._HALLUCINATED_MD_LINK_RE.search, GEMINI),
    "public address": (solo_loop._FABRICATED_SUPABASE_PUBLIC_RE.search, ("https://", "a", ".supabase.co", "/storage/v1/object/public/")),
    "will use": (solo_loop._TOOL_INTENT_PHRASES.search, ("I", " ", "will", " ", "a", " ", "tool")),
    "let me": (solo_loop._TOOL_INTENT_PHRASES.search, ("let", " ", "me", " ", "now", " ", "call")),
    "now I": (solo_loop._TOOL_INTENT_PHRASES.search, ("next", " ", "I", " ", "need", " ", "to", " ", "use")),
    "may I": (solo_loop._TOOL_MENTION_HINT_PHRASES.search, ("would", " ", "you", " ", "like", " ", "me", " ", "to", " ", "proceed")),
    "links of a summary": (agent_summary.sanitize_internal_urls, LINK),
    "links cut off": (agent_summary.truncate_preserving_links, LINK),
    "signed links": (said(lambda m: url_preservation.extract_signed_urls_from_messages([m])), LINK),
    "signed addresses": (said(lambda m: url_preservation.build_url_placeholder_mapping([m])), SIGNED),
    "places of signed links": (
        lambda text: url_preservation.expand_url_placeholders(text, {"{{DOWNLOAD:b}}": "c"}), ("{{", "DOWNLOAD:", "a", "}", "}"),
    ),
    "missing signed link": (lambda text: url_preservation.restore_signed_urls(text, STORED), ("[", "a", "](", "b.pdf", "d", ")")),
    "quoted new file": (created, ("Created ", "'", "a", ".", "xlsx", "'")),
    "new file": (created, ("Created", ":", " ", "a", ":", "b", ".", "xlsx", ".")),
    "fenced answer": (lambda text: parse_liaison_response(text, {"w"}), ("```", "json", " ", "{", '"a":', "{", "}", "}", "```")),
    "answer in a text": (lambda text: parse_liaison_response(text, {"w"}), ("so ", "{", '"a"', ":", "{", "}", ",", '"b":1', "}")),
    "file of a message": (lambda text: document_ingestion_node._collect_shared_file_refs(text, []), FILE),
    "text of a file": (lambda text: document_ingestion_node._collect_shared_file_refs(text, []), TEXT),
    "place of a file": (document_ingestion_node._FILE_URL_RE.search, ("storage_path='", "a", "'")),
    "number of a file": (document_ingestion_node._DOC_ID_RE.search, ("document_id:", " ", "a")),
    "code": (code_exec_agent._extract_code_blocks, ("```", "python", " ", "\n", "x = 1", "\n", "```")),
    "mention": (spoken_to, ("<@", "U1", "|", "bot", ">")),
}


@pytest.mark.parametrize("read,parts", READERS.values(), ids=READERS)
def test_a_long_text_is_read_at_once(read, parts):
    """The beginning up to each part, over and over, and once with that part over and over."""
    for part, begin in zip(parts, accumulate(parts)):
        for text in (begin * (LONG // len(begin)), begin + part * (LONG // len(part))):
            for end in ("", "x", "\n\n"):
                with quick():
                    read(text + end)


IMAGE = "![a (1)](https://a.co/storage/v1/object/sign/b.png?token=c)"


def test_images_are_still_found():
    for text, uploaded, image in (
        (IMAGE, True, True), (f"{IMAGE}\n\n{IMAGE}", True, True), (IMAGE.replace("sign", "public"), False, True),
        ("https://a.co/storage/v1/object/sign/b.png", False, False), (f"{IMAGE} and a longer text about it", True, False),
        ("![a](b.png)", False, False), (f"![b](https://a.co/b.png) {IMAGE}", True, True),
    ):
        assert solo_loop._has_real_uploaded_image(AIMessage(content=text)) == uploaded
        assert validation._is_image_generation_output(text) == image
        assert evaluator_node._is_image_generation_output(text) == image
        assert sequential_evaluator_node._is_image_output(text) == image


def test_links_are_still_found():
    inner, web = "https://a.supabase.co/storage/b (1).pdf", "https://en.wikipedia.org/wiki/Rome_(city)"
    assert agent_summary.sanitize_internal_urls(f"See [1] [file]({inner.replace(' (1)', '')}) and [Rome]({web}) https://b.co") == (
        f"See [1] file and [Rome]({web}) https://b.co"
    )
    cut = agent_summary.truncate_preserving_links("x" * 50 + " [a](https://b.co/c)", 20)
    assert "[a](https://b.co/c)" in cut
    signed = "https://a.co/storage/v1/object/sign/b.pdf?token=c"
    for text in (f"[b.pdf]({signed})", f"at {signed}"):
        assert list(url_preservation.build_url_placeholder_mapping([AIMessage(content=text)])) == [signed]
    assert url_preservation.build_url_placeholder_mapping([AIMessage(content="https://a.co/b")]) == {}


def test_the_places_of_signed_links_are_still_filled():
    text = "See [b]({{DOWNLOAD:b.pdf:2}}), {{DOWNLOAD:c d.pdf}} and {{DOWNLOAD:other}} {{x}}"
    places = {"{{DOWNLOAD:b.pdf:2}}": "https://a.co/2", "{{DOWNLOAD:c d.pdf}}": "https://a.co/c"}
    assert url_preservation.expand_url_placeholders(text, places) == (
        "See [b](https://a.co/2), https://a.co/c and {{DOWNLOAD:other}} {{x}}"
    )


@pytest.mark.parametrize("text,added", [
    ("See b.pdf", True), ("See [the file](files/b.pdf)", False), ("See [1] [B](https://b.co/b.pdf?x=y) there", False),
    ("See [b.pdf](https://b.co/c)", True), ("[a](b.co) and (b.pdf)", True), ("[b.pdf", True), ("no file", False),
])
def test_a_signed_link_is_added_only_when_the_text_has_none_to_the_file(text, added):
    restored = url_preservation.restore_signed_urls(text, STORED)
    assert restored == (f"{text}\n\n**Download:** [b.pdf]({STORED['b.pdf']})" if added else text)


@pytest.mark.parametrize("text,name", [
    ("Workbook 'a b.xlsx' created", "a b.xlsx"), ("Created: a.xlsx", "a.xlsx"), ("Created:a.b.xlsx.", "a.b.xlsx"),
    ("Saved: C:\\x\\a.xlsx now", "C:\\x\\a.xlsx"), ("a:: a.pptx", "a.pptx"), ("ok: done path: /x/a.pptx, b", "/x/a.pptx"),
    ("a.xlsx", None), ("Created: it", None), ("Created: .xlsx", None), ("Created:", None),
])
def test_the_name_of_a_new_file_is_still_found(text, name):
    assert created(text) == name


@pytest.mark.parametrize("text", [
    '{"primary_workflow_id": "w"}', '```json\n{"primary_workflow_id": "w"}\n```', '```\n{"primary_workflow_id": "w"}```',
    'So: {"primary_workflow_id": "w", "why": {"a": {"b": 1}}} is it', 'ok ```JSON {"primary_workflow_id": "w"} ``` done',
])
def test_the_answer_of_the_liaison_is_still_read(text):
    assert parse_liaison_response(text, {"w"}).primary_workflow_id == "w"


@pytest.mark.parametrize("text", ["", "none", "{", "{a}", "```json", '["w"]', "[" * LONG, '{"a":' * LONG])
def test_an_answer_without_one_is_empty(text):
    with quick():
        assert parse_liaison_response(text, {"w"}).primary_workflow_id is None
