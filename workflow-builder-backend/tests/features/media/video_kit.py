"""The video API of OpenRouter as the tests see it, after its documentation. No answer of it comes from a paid call."""

import asyncio
import json

import httpx

MP4 = b"\x00\x00\x00\x18ftypisom" + b"v" * 3000
BASE = "https://openrouter.ai/api/v1"


class Videos:
    """``orders``, ``checks`` and ``fetches``: what is answered next, the last one again and again. Each is a status, an
    exception, an answer, or a function of the request that gives one of these. ``made``: the orders by their key."""

    def __init__(self) -> None:
        self.orders: list = [self.take]
        self.checks: list = [status("completed", cost=0.5)]
        self.fetches: list = [MP4]
        self.asked: list[httpx.Request] = []
        self.made: dict[str, bytes] = {}
        self.polling_url: str | None = None

    def take(self, request: httpx.Request) -> dict | int:
        if "generate_audio" in json.loads(request.content):  # the model of the tests always makes sound
            return 400
        key = request.headers["idempotency-key"]
        if self.made.setdefault(key, request.content) != request.content:
            return 422
        job = f"job-{list(self.made).index(key) + 1}"
        return {"id": job, "polling_url": self.polling_url or f"{BASE}/videos/{job}", "status": "pending"}

    async def handle(self, request: httpx.Request) -> httpx.Response:
        self.asked.append(request)
        path = request.url.path
        answers = self.orders if request.method == "POST" else self.fetches if path.endswith("/content") else self.checks
        answer = answers.pop(0) if len(answers) > 1 else answers[0]
        while callable(answer):
            answer = answer(request)
            if asyncio.iscoroutine(answer):
                answer = await answer
        if isinstance(answer, Exception):
            raise answer
        if isinstance(answer, httpx.Response):
            return answer
        if isinstance(answer, int):
            return httpx.Response(answer, stream=httpx.ByteStream(b'{"error": {"message": "secret text sk-own"}}'))
        if isinstance(answer, bytes):
            return httpx.Response(200, stream=httpx.ByteStream(answer))
        return httpx.Response(202 if request.method == "POST" else 200, stream=httpx.ByteStream(json.dumps(answer).encode()))

    def sent(self, method: str) -> list[httpx.Request]:
        return [request for request in self.asked if request.method == method]

    @property
    def bodies(self) -> list[dict]:
        return [json.loads(content) for content in self.made.values()]


def status(said: str, cost: float | None = None) -> dict:
    return {
        "id": "job-1", "status": said, "error": "secret text sk-own" if said == "failed" else None,
        "unsigned_urls": ["https://evil.example/v.mp4"], **({"usage": {"cost": cost}} if cost is not None else {}),
    }
