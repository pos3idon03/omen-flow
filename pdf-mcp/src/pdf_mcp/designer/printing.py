"""Asks Gotenberg to print the HTML. The answer comes in time, or a sentence says that it does not."""

from __future__ import annotations

import asyncio

import httpx

from pdf_mcp import converter

PATH = "/forms/chromium/convert/html"
SECONDS = 30  # the backend waits 120 seconds: up to 75 go to its check of the claims, and some 12 to draw the largest plan


class PrintError(RuntimeError):
    """A sentence for the model."""


async def to_pdf(html: str) -> bytes:
    fields = {"preferCssPageSize": "true", "printBackground": "true", "generateTaggedPdf": "true", "generateDocumentOutline": "true"}
    try:
        async with asyncio.timeout(SECONDS), httpx.AsyncClient(timeout=httpx.Timeout(SECONDS, connect=5)) as client:
            answer = await client.post(f"{converter.GOTENBERG_URL}{PATH}", data=fields,
                                       files={"files": ("index.html", html.encode(), "text/html")})
            answer.raise_for_status()
    except (TimeoutError, httpx.TimeoutException) as exc:
        raise PrintError("The service that prints PDFs did not answer in time. The plan is fine. Call again once, with fewer or "
                         "smaller pictures if there are many.") from exc
    except httpx.HTTPError as exc:
        raise PrintError("The service that prints PDFs is not available now. The plan is fine. Try again once in a minute; if it "
                         "fails again, tell the user.") from exc
    if not answer.content.startswith(b"%PDF"):
        raise PrintError("The service that prints PDFs gave no PDF. Try again once; if it fails again, tell the user.")
    return answer.content
