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


CATEGORY_ALLOWED_EXTENSIONS: dict[TemplateCategory, set[str]] = {
    TemplateCategory.PRESENTATION: {"pptx", "ppt"},
    TemplateCategory.NEWSLETTER: {"pdf", "docx", "doc"},
    TemplateCategory.SPREADSHEET: {"xlsx", "xls", "csv"},
    TemplateCategory.REPORT: {"pdf", "docx", "doc"},
    TemplateCategory.OTHER: {"pptx", "ppt", "pdf", "docx", "doc", "xlsx", "xls", "csv"},
}

MAX_TEMPLATE_SIZE = 25 * 1024 * 1024  # 25 MB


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
    is_default: bool = False
    created_at: Optional[str] = None
    updated_at: Optional[str] = None
