"""However a file is sent along, the model gets no address of the app's own network and no path out of the shared folder."""

import pytest

from app.features.llm_compare import llm_compare_manager
from app.features.simulator import suite_runner
from app.features.tools import tool_playground
from app.features.workflow import agent_tester, node_tester, workflow_executor

WITH_FILES = [workflow_executor, agent_tester, node_tester, tool_playground, suite_runner]


def image(url):
    return {"file_type": "image", "original_name": "a.png", "image_url": url, "extracted_text": "a cat"}


@pytest.mark.parametrize("module", [*WITH_FILES, llm_compare_manager])
def test_an_image_of_the_private_network_is_left_out(module):
    build = module.build_human_message if module in WITH_FILES else module._build_human_message
    content = build("Look", [image("http://169.254.169.254/latest"), image("http://127.0.0.1:3000/x.png")]).content
    assert isinstance(content, str) and "a cat" in content
    content = build("Look", [image("https://8.8.8.8/a.png")]).content
    assert content[1] == {"type": "image_url", "image_url": {"url": "https://8.8.8.8/a.png", "detail": "high"}}


@pytest.mark.parametrize("module", WITH_FILES)
@pytest.mark.parametrize("kind", ["pdf", "document"])
def test_a_shared_file_stays_in_the_shared_folder(module, kind):
    text = module.build_human_message(
        "Read", [{"file_type": kind, "original_name": "a", "shared_filename": "../../etc/passwd"}],
    ).content
    assert "shared_filename: passwd," in text and ".." not in text


def test_there_is_one_way_to_build_it():
    assert len({module.build_human_message for module in WITH_FILES}) == 1
