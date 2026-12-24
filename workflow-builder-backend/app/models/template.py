"""Document template model and category enum."""

import uuid
from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field


class TemplateCategory(str, Enum):
    PRESENTATION = "presentation"
    NEWSLETTER = "newsletter"
    SPREADSHEET = "spreadsheet"
    REPORT = "report"
    OTHER = "other"
    IMAGE = "image"
    LOGO = "logo"
    PALETTE = "palette"  # only colors, without a file


PICTURES = {TemplateCategory.IMAGE, TemplateCategory.LOGO}
_NO_DOCUMENTS = {TemplateCategory.IMAGE.value, TemplateCategory.LOGO.value, TemplateCategory.PALETTE.value}
_PICTURE_EXTENSIONS = {"png", "jpg", "jpeg", "webp"}

CATEGORY_ALLOWED_EXTENSIONS: dict[TemplateCategory, set[str]] = {
    TemplateCategory.PRESENTATION: {"pptx", "ppt"},
    TemplateCategory.NEWSLETTER: {"pdf", "docx", "doc"},
    TemplateCategory.SPREADSHEET: {"xlsx", "xls", "csv"},
    TemplateCategory.REPORT: {"pdf", "docx", "doc"},
    TemplateCategory.OTHER: {"pptx", "ppt", "pdf", "docx", "doc", "xlsx", "xls", "csv"},
    TemplateCategory.IMAGE: _PICTURE_EXTENSIONS,
    TemplateCategory.LOGO: _PICTURE_EXTENSIONS,
}


def is_document(category: str) -> bool:
    return category not in _NO_DOCUMENTS


MAX_TEMPLATE_SIZE = 25 * 1024 * 1024  # 25 MB
MAX_PICTURE_SIZE = 10 * 1024 * 1024  # 10 MB


class DocumentTemplate(BaseModel):
    id: uuid.UUID = Field(default_factory=uuid.uuid4)
    name: str
    category: TemplateCategory
    file_type: str
    file_size: int = 0
    storage_path: str = ""
    description: str = ""
    tags: list[str] = Field(default_factory=list)
    markdown_content: str = ""
    colors: list[dict[str, str]] = Field(default_factory=list)
    width: Optional[int] = None
    height: Optional[int] = None
    is_default: bool = False
    created_at: Optional[str] = None
    updated_at: Optional[str] = None
