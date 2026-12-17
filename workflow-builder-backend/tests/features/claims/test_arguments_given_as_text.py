"""A model sometimes writes a list or an object as a text with JSON in it, which the services read all the same.

So the files in it are tagged and its sentences are compared too, as the loader puts all three around a tool.
"""

import json

import pytest
from langchain_core.messages import HumanMessage
from langchain_core.tools import StructuredTool, ToolException

from app.features.claims.check import CHECKED, material_of_run
from app.features.shared_files import names
from app.features.tools.loaders import mcp
from app.utils.tool_outcome import clearly_refused
from tests.features.claims.test_claims_have_support import FACTS, UNSUPPORTED, Model

OBJECTS = {"type": "array", "items": {"type": "object"}}
SCHEMA = {"type": "object", "properties": {
    "filename": {"type": "string"}, "title": {"type": "string"}, "note": {"anyOf": [{"type": "string"}, {"type": "null"}]},
    **dict.fromkeys(("slides", "parts", "pages", "sheets", "changes"), OBJECTS),
    "theme": {"anyOf": [{"type": "object"}, {"type": "null"}]}, "position": {"type": "integer"}, "open": {},
}}
PLAN = {"title": UNSUPPORTED[0], "image_path": "b.png", "rows": [[{"kind": "text", "text": "x", "source_filename": "b.csv"}]]}
# What each tool takes, and the argument with its plan.
PLANS = {name: "changes" if "revise" in name else {"powerpoint": "slides", "word": "parts", "pdf": "pages", "excel": "sheets"}[name.split("_")[0]]
         for name in CHECKED}


async def load(monkeypatch, name):
    """The tool as an agent gets it from the loader, and what reaches the service."""
    ran = []

    async def call(runtime=None, **arguments):
        ran.append(arguments)
        return [{"type": "text", "text": '"a.x" is ready'}], None

    kind, _, plain = name.partition("_")
    made = StructuredTool(name=plain, description="x", args_schema=SCHEMA, coroutine=call, response_format="content_and_artifact")

    class Client:
        def __init__(self, *_args):
            pass

        async def get_tools(self):
            return [made]

    monkeypatch.setattr("langchain_mcp_adapters.client.MultiServerMCPClient", Client)
    [loaded] = await mcp._internal_toolkit_loader(kind, kind)({})
    assert loaded.name == name
    return loaded, ran


def plan_for(name):
    return [{"number": 2, "title": UNSUPPORTED[0], **{part: PLAN for part in ("slide", "part", "page", "sheet")}}] if "revise" in name else [PLAN]


@pytest.mark.parametrize("times", [1, 2])
@pytest.mark.parametrize("name", CHECKED)
async def test_its_files_are_those_of_the_run_and_its_sentences_are_checked(monkeypatch, name, times):
    made, ran = await load(monkeypatch, name)
    text = plan_for(name)
    for _ in range(times):
        text = json.dumps(text)
    arguments = {"filename": "a.x", PLANS[name]: text, "theme": json.dumps({"image_path": "b.png"})}
    with material_of_run(Model(UNSUPPORTED), [HumanMessage(FACTS)]):
        with pytest.raises(ToolException, match="Tourism supports prices"):
            await made.coroutine(**arguments)
    assert ran == []
    await made.coroutine(**arguments)
    assert isinstance(ran[0][PLANS[name]], list) and ran[0]["theme"] == {"image_path": names.own_name("b.png")}
    sent = json.dumps(ran[0])
    assert names.own_name("b.csv") in sent and '"b.csv"' not in sent and '"b.png"' not in sent


@pytest.mark.parametrize("value,why", [
    ('[{"title": "x"}', "line 1 column 16"), ("the slides", "line 1 column 1"), ('{"title": "x"}', "a list"), ("3", "a list"), ("", "line 1"),
    ("[" * 100_000, "a list"), ("null", "a list"),
])
async def test_what_is_no_list_goes_back_with_the_reason(monkeypatch, value, why):
    made, ran = await load(monkeypatch, "powerpoint_design_presentation")
    said = await made.ainvoke({"filename": "a.pptx", "slides": value})
    assert said.startswith("Error: Invalid arguments for tool powerpoint_design_presentation") and why in said
    assert '"slides"' in said and clearly_refused(said) and ran == [] and len(said) < 500


async def test_an_object_that_may_be_left_out(monkeypatch):
    made, ran = await load(monkeypatch, "word_design_document")
    await made.coroutine(filename="a.docx", theme="null", parts=[])
    with pytest.raises(ToolException, match="an object"):
        await made.coroutine(filename="a.docx", theme="[1]", parts=[])
    assert [one["theme"] for one in ran] == [None]


async def test_texts_and_numbers_stay_as_they_are(monkeypatch):
    """Also JSON inside of a plan: a service reads only what stands at the top."""
    made, ran = await load(monkeypatch, "word_create_document")
    given = {"title": '["a"]', "note": '{"a": 1}', "position": "3", "parts": [{"text": '[{"image_path": "b.png"}]'}], "open": "[a] word"}
    await made.coroutine(filename="a.docx", **given)
    assert {key: ran[0][key] for key in given} == given


async def test_an_argument_of_any_kind_is_read_as_the_service_reads_it(monkeypatch):
    made, ran = await load(monkeypatch, "word_create_document")
    await made.coroutine(filename="a.docx", open='{"image_path": "b.png"}')
    assert ran[0]["open"] == {"image_path": names.own_name("b.png")}
