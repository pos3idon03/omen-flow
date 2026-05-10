from pydantic import BaseModel


class ImageOcrResponse(BaseModel):
    filename: str
    extracted_text: str
