from pydantic import BaseModel


class DocumentReadResponse(BaseModel):
    filename: str
    method: str
    extracted_text: str
    total_pages: int = 0
