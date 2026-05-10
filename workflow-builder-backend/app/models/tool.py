"""Tool model for capabilities attached to agents."""

import uuid
from typing import Optional

from pydantic import BaseModel, Field

from app.models.enums import AuthMethod, ToolType, TransportType


class Tool(BaseModel):
    id: uuid.UUID = Field(default_factory=uuid.uuid4)
    name: str
    description: str = ""
    instructions: str = ""
    source_tool: Optional[str] = None
    url: Optional[str] = None
    api_key: Optional[str] = None
    transport: TransportType = TransportType.HTTP
    tool_type: ToolType = ToolType.MCP
    auth_method: Optional[AuthMethod] = None

    @property
    def is_builtin(self) -> bool:
        return bool(self.source_tool)

    def update_skill(
        self,
        name: Optional[str] = None,
        description: Optional[str] = None,
        instructions: Optional[str] = None,
        url: Optional[str] = None,
        api_key: Optional[str] = None,
        transport: Optional[TransportType] = None,
        tool_type: Optional[ToolType] = None,
    ) -> None:
        if name is not None:
            self.name = name
        if description is not None:
            self.description = description
        if instructions is not None:
            self.instructions = instructions
        if url is not None:
            self.url = url
        if api_key is not None:
            self.api_key = api_key
        if transport is not None:
            self.transport = transport
        if tool_type is not None:
            self.tool_type = tool_type
