"""FastMCP server: designs PDFs from a plan, and converts Office files to PDF."""

from __future__ import annotations

import logging
from typing import Any

from mcp.server.fastmcp import FastMCP

from pdf_mcp import converter
from pdf_mcp.designer import maker
from pdf_mcp.designer.plan import describe
from pdf_mcp.schemas import ConvertFileInput, ConvertUrlInput

_logger = logging.getLogger(__name__)

mcp = FastMCP("pdf-mcp")


@mcp.tool(description=describe())
async def design_pdf(
    filename: str,
    title: str,
    language: str,
    pages: list[dict[str, Any]],
    format: str = "brochure",
    paper: str = "A4",
    theme: dict[str, Any] | None = None,
) -> str:
    return await maker.design_pdf(filename, title, language, pages, theme, format, paper)


@mcp.tool(description=f"""Change a PDF that design_pdf made. Read it first with read_pdf_plan.

changes is a list of:
{maker.describe_changes()}
All numbers mean the pages of the plan as they were before this call. The whole PDF is drawn again, with the same look.
A PDF that somebody changed with another program is refused, so that their work is not lost.""")
async def revise_pdf(filename: str, changes: list[dict[str, Any]]) -> str:
    return await maker.revise_pdf(filename, changes)


@mcp.tool()
async def read_pdf_plan(filename: str) -> str:
    """Read the plan of a PDF that design_pdf made: title, language, format, paper, theme and each page by its number.

    Use it before revise_pdf.
    """
    return await maker.read_pdf_plan(filename)


@mcp.tool()
async def convert_file_to_pdf(filename: str) -> str:
    """Convert a .docx or .pptx file from the shared workdir to PDF.

    The source file must already exist in the shared volume (e.g. created
    by the Word or PowerPoint MCP tools). The resulting PDF is saved to
    the same shared workdir.

    Args:
        filename: Name of the source file ending in .docx or .pptx
                  (e.g. 'report.docx', 'slides.pptx').

    Returns:
        Success message with the output PDF filename and size.
    """
    inp = ConvertFileInput(filename=filename)
    return await converter.convert_local_file(inp)


@mcp.tool()
async def convert_url_to_pdf(
    url: str,
    output_filename: str | None = None,
) -> str:
    """Download a remote .docx or .pptx document and convert it to PDF.

    The file is downloaded from the given URL, saved to the shared workdir,
    converted to PDF via Gotenberg, and the PDF is saved alongside it.

    Args:
        url: Public URL pointing to a .docx or .pptx file.
        output_filename: Optional desired PDF filename (must end in .pdf).
                         If omitted, the name is derived from the URL
                         (e.g. 'report.docx' becomes 'report.pdf').

    Returns:
        Success message with the output PDF filename and size.
    """
    inp = ConvertUrlInput(url=url, output_filename=output_filename)
    return await converter.convert_from_url(inp)
