from dataclasses import dataclass, field
from datetime import datetime
from uuid import UUID


@dataclass
class User:
    id: UUID
    email: str
    username: str
    created_at: datetime
    updated_at: datetime
    display_name: str = ""
    avatar_url: str = ""
