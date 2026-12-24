"""The page of a Builder who talks with the workflow planner, the worker behind it, and a model with a script."""

import asyncio
import json

from langchain_core.messages import AIMessage

from app.features.queue import worker

URL = "/workflow-planner"
GMAIL = {"id": "id-gmail", "name": "Gmail", "source_tool": None, "description": "Mail", "url": "https://mail.example", "api_key": "secret"}


def says(say: str = "", made=None) -> str:
    return json.dumps({"say": say, "plan": made})


class Panel:
    """The page of ann in the builder, the worker, and the model."""

    def __init__(self, client, db, redis) -> None:
        self.client, self.db, self.redis = client, db, redis
        self.answers: list = []
        self.asked: list[list[str]] = []  # the messages of each call
        self.thinks = asyncio.Event()

    async def ainvoke(self, messages):
        self.asked.append([m.content for m in messages])
        answer = self.answers.pop(0)
        self.thinks.set()
        if answer is None:
            await asyncio.Event().wait()
        if isinstance(answer, Exception):
            raise answer
        return AIMessage(answer)

    async def start(self, intent="Sort my mail", status=200, **more) -> dict:
        response = await self.client.post(f"{URL}/start", json={"intent": intent, **more})
        assert response.status_code == status, response.text
        return response.json()

    async def work(self, job_try: int = 1):
        job = self.redis.jobs[0]
        try:
            return await getattr(worker, job.name)({"job_try": job_try}, *job.args, **job.kwargs)
        finally:
            self.redis.jobs.remove(job)

    async def open(self, conversation_id) -> dict:
        response = await self.client.get(f"{URL}/conversations/{conversation_id}")
        assert response.status_code == 200, response.text
        return response.json()

    async def turn(self, intent, *answers, **more) -> tuple[str, dict]:
        """Ask, and let the worker answer. Returns the conversation and its last message."""
        self.answers = list(answers)
        conversation_id = (await self.start(intent, **more))["conversation_id"]
        await self.work()
        return conversation_id, (await self.open(conversation_id))["messages"][-1]
