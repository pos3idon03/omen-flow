"""Gemini cannot call a tool when it is also given an image, so it gets the address of it. Without tools it gets the image."""

import pytest

from tests.features.guardrails.test_one_rule_for_a_whole_run import (  # noqa: F401
    ADDRESS,
    ASKED,
    go,
    hosted,
    in_a_row,
    node,
    with_a_tool,
)

IN_THE_TEXT = f"[Attached image URL: {ADDRESS}]"
DOCUMENT = "\n[PDF document 'a.pdf' uploaded — 3 pages, document_id: d-1]\n[Attachment info: storage_path='x']"
DEBATE = {"perspectives": [{"name": "Ann", "stance": "for"}], "max_rounds": 1}


def seen(hosted, model: str = "gemini-a") -> list[tuple[bool, bool, bool]]:  # noqa: F811
    """Of each call: whether it had tools, the image, and the address in the text."""
    return [
        (bool(sent["tools"]), "image_url" in given, IN_THE_TEXT in given)
        for (name, sent), given in zip([s for s in hosted.sent if s[0] == model], hosted.given(model))
    ]


async def test_an_agent_with_any_tool_gets_the_address(hosted, with_a_tool):  # noqa: F811
    await go(in_a_row(node("a", "gemini-a", skills=["s"])))
    assert (True, False, True) in seen(hosted) and all(not image for _, image, _ in seen(hosted))


async def test_also_with_a_tool_that_it_gets_for_this_message_only(hosted, with_a_tool):  # noqa: F811
    await go(in_a_row(node("a", "gemini-a")), [{"type": "text", "text": f"Compare{DOCUMENT}"}, ASKED[1]])
    assert (True, False, True) in seen(hosted) and all(not image for _, image, _ in seen(hosted))


async def test_also_in_the_deep_mode_which_always_has_tools(hosted, with_a_tool):  # noqa: F811
    await go(in_a_row(node("a", "gemini-a", execution_mode="deep_agent")))
    assert seen(hosted)[0] == (True, False, True)


@pytest.mark.parametrize("config", [{}, {"tool_configs": {"s": {"to": "x"}}}])
async def test_an_agent_without_a_tool_sees_the_image(hosted, with_a_tool, config):  # noqa: F811
    """Settings can be left of a tool that it no longer has."""
    await go(in_a_row(node("a", "gemini-a", **config)))
    assert seen(hosted) == [(False, True, False)]


async def test_so_it_does_in_a_mode_that_uses_no_tools(hosted, with_a_tool):  # noqa: F811
    await go(in_a_row(node("a", "gemini-a", skills=["s"], execution_mode="debate", debate_config=DEBATE)))
    assert all(call == (False, True, False) for call in seen(hosted)) and seen(hosted)


async def test_so_it_does_after_an_agent_with_tools(hosted, with_a_tool):  # noqa: F811
    await go(in_a_row(node("a", "gemini-a", skills=["s"]), node("b", "gemini-b")))
    assert seen(hosted, "gemini-b") == [(False, True, False)]


async def test_another_vendor_gets_the_image_also_with_tools(hosted, with_a_tool):  # noqa: F811
    await go(in_a_row(node("a", "openai-a", skills=["s"])))
    assert seen(hosted, "openai-a")[0] == (True, True, False)
