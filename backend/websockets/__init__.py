"""WebSocket endpoints and connection management."""

from websockets.coverage import manager
from websockets.coverage import router as coverage_ws_router

__all__ = ["manager", "coverage_ws_router"]
