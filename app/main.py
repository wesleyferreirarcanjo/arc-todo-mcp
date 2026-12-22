from __future__ import annotations

import contextlib

from fastapi import FastAPI

from app.mcp_server import (
    build_mcp_asgi_app,
    build_mcp_server,
    mcp_lifespan,
    split_ops_keys,
)
from app.tool_settings import fetch_enabled_tool_keys


@contextlib.asynccontextmanager
async def lifespan(application: FastAPI):
    enabled_keys = await fetch_enabled_tool_keys()
    main_keys, on_demand, ops_keys = split_ops_keys(enabled_keys)
    _, session_manager = build_mcp_server(main_keys, on_demand=on_demand)
    _, ops_manager = build_mcp_server(ops_keys, name="arc-ops")
    application.mount("/mcp-ops", build_mcp_asgi_app(ops_manager))
    application.mount("/mcp", build_mcp_asgi_app(session_manager))
    async with mcp_lifespan(session_manager), mcp_lifespan(ops_manager):
        yield


app = FastAPI(title="Arc Todo MCP", lifespan=lifespan)


@app.get("/health")
async def health_check():
    return {"status": "ok"}
