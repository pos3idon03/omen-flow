"""The outside world of the end-to-end tests: a model, images, videos, Slack, Telegram, an MCP server and a
search engine.

Everything that the app sends is recorded. Tests read it with ``GET /control/records`` and tell the model
what to answer with ``POST /control/rules`` (see ``model.py``).
"""

from contextlib import asynccontextmanager

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, PlainTextResponse
from starlette.routing import Mount, Route

import bank
import channels
import images
import model
import rights
import videos
from records import records


async def health(_: Request) -> PlainTextResponse:
    return PlainTextResponse("ok")


async def get_records(request: Request) -> JSONResponse:
    """Filters: ``service``, ``name`` and any number of ``has`` (texts that the record must contain)."""
    q = request.query_params
    return JSONResponse(records.find(q.get("service"), q.get("name"), q.getlist("has")))


async def search(request: Request) -> JSONResponse:
    """What the bundled SearXNG asks in place of the search engines of the internet."""
    query = request.query_params["q"]
    records.add("search", "query", {"query": query})
    return JSONResponse({"results": [{
        "url": "https://news.example/first", "title": f"All about {query}", "content": f"Snippet for {query}",
    }]})


@asynccontextmanager
async def lifespan(_: Starlette):
    async with bank.server.session_manager.run():
        yield


app = Starlette(lifespan=lifespan, routes=[
    Route("/health", health),
    Route("/control/records", get_records),
    Route("/control/rules", model.add_rule, methods=["POST"]),
    Route("/control/release/{name}", model.release, methods=["POST"]),
    Route("/control/people/{user_id}", rights.add_person, methods=["PUT"]),
    Route("/internal/users/{user_id}/rights", rights.rights),
    Route("/internal/users/contacts", rights.contacts, methods=["POST"]),
    Route("/v1/models", model.models),
    Route("/v1/chat/completions", model.chat, methods=["POST"]),
    Route("/v1/embeddings", model.embeddings, methods=["POST"]),
    Route("/openrouter/images", images.draw, methods=["POST"]),
    Route("/openrouter/videos", videos.order, methods=["POST"]),
    Route("/openrouter/videos/{job}", videos.check),
    Route("/openrouter/videos/{job}/content", videos.content),
    Route("/slack/actions/{name:path}", channels.slack_response, methods=["POST"]),
    Route("/slack/{method}", channels.slack, methods=["POST"]),
    Route("/telegram/bot{token}/{method}", channels.telegram, methods=["GET", "POST"]),
    Route("/telegram/file/bot{token}/{path:path}", channels.telegram_file),
    Route("/search", search),
    Mount("/bank", bank.app),
])
