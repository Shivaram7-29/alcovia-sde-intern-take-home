from __future__ import annotations

from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.auth import authenticate_caller
from app.models import ToolCallRequest, ToolError, ToolException, ToolResponse
from app.store import DataStore
from app.tools import TOOL_REGISTRY


def create_app(
    data_dir: str = "data",
    actions_log_path: str = "actions_log.jsonl",
) -> FastAPI:
    application = FastAPI(
        title="Alcovia Assistant Tool Layer",
        version="1.0.0",
    )
    store = DataStore(data_dir=data_dir, actions_log_path=actions_log_path)
    application.state.store = store

    @application.exception_handler(RequestValidationError)
    def validation_exception_handler(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        body = ToolResponse(
            ok=False,
            error=ToolError(
                code="invalid_request",
                message=f"Malformed request payload: {exc.errors()}",
            ),
        ).model_dump(exclude_none=True)
        return JSONResponse(status_code=400, content=body)

    @application.get("/tools")
    def get_tools() -> dict[str, Any]:
        return {
            "tools": [
                {
                    "name": name,
                    "description": spec["description"],
                    "arguments": spec["arguments"],
                }
                for name, spec in TOOL_REGISTRY.items()
            ]
        }

    @application.post("/tools/{tool_name}")
    def call_tool(tool_name: str, payload: ToolCallRequest, request: Request) -> JSONResponse:
        current_store: DataStore = request.app.state.store
        spec = TOOL_REGISTRY.get(tool_name)
        if not spec:
            body = ToolResponse(
                ok=False,
                error=ToolError(code="not_found", message=f"Unknown tool: {tool_name}"),
            ).model_dump(exclude_none=True)
            return JSONResponse(status_code=404, content=body)

        try:
            caller = authenticate_caller(current_store, payload.caller_id, payload.role)
            data = spec["handler"](current_store, caller, payload.args or {})
            body = ToolResponse(ok=True, data=data).model_dump(exclude_none=True)
            return JSONResponse(status_code=200, content=body)
        except ToolException as exc:
            body = ToolResponse(
                ok=False,
                error=ToolError(code=exc.code, message=exc.message),
            ).model_dump(exclude_none=True)
            return JSONResponse(status_code=200, content=body)

    @application.post("/reset")
    def reset_state(request: Request) -> dict[str, Any]:
        current_store: DataStore = request.app.state.store
        current_store.reset()
        return {"ok": True, "data": {"status": "reset"}}

    return application


app = create_app()
