from __future__ import annotations

from typing import Any, Literal
from pydantic import BaseModel, Field

Role = Literal["teen", "parent", "coach"]
ErrorCode = Literal["forbidden", "not_found", "invalid_request", "needs_clarification"]


class ToolCallRequest(BaseModel):
    caller_id: str
    role: str
    args: dict[str, Any] | None = Field(default_factory=dict)


class ToolError(BaseModel):
    code: ErrorCode
    message: str


class ToolResponse(BaseModel):
    ok: bool
    data: dict[str, Any] | None = None
    error: ToolError | None = None


class ToolException(Exception):
    def __init__(self, code: ErrorCode, message: str) -> None:
        super().__init__(message)
        self.code: ErrorCode = code
        self.message = message
