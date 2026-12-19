"""The chat with one agent shows what was streamed, which is from before its pictures are stored."""

from langchain_core.messages import AIMessage

from app.dal import storage_dal
from app.features.workflow import agent_tester
from app.utils.errors import FileNotStoredError
from app.utils.image_upload import NOT_STORED


async def test_the_chat_says_that_a_picture_was_not_stored(agents, team, monkeypatch):
    async def full(*args, **kwargs):
        raise FileNotStoredError

    monkeypatch.setattr(storage_dal, "upload_file", full)
    images = [{"type": "image_url", "image_url": {"url": "data:image/png;base64,eA=="}}]
    team.says(AIMessage(content="Here it is.", additional_kwargs={"images": images}))
    told = [event async for event in agent_tester.run_standalone_agent_stream("a-1", "Draw a cat", thread_id="t-1")]
    assert f"Here it is.\n\n{NOT_STORED} {FileNotStoredError().message}" in told[-1]["response"], told
