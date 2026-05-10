"""FastMCP server exposing PDF conversion tools."""

from __future__ import annotations

import logging

from mcp.server.fastmcp import FastMCP

from pdf_mcp import converter
from pdf_mcp.schemas import ConvertFileInput, ConvertUrlInput

_logger = logging.getLogger(__name__)

mcp = FastMCP("pdf-mcp")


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
