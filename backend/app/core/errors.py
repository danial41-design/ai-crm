from uuid import uuid4

from fastapi import Request
from fastapi.responses import ORJSONResponse

from app.core.logging import logger


async def unhandled_error_handler(request: Request, exc: Exception) -> ORJSONResponse:
    request_id = getattr(request.state, "request_id", str(uuid4()))
    logger.exception(
        "unhandled_request_error",
        request_id=request_id,
        method=request.method,
        path=request.url.path,
        exception_type=type(exc).__name__,
    )
    return ORJSONResponse(
        status_code=500,
        content={
            "code": "INTERNAL_ERROR",
            "message": "An internal error occurred",
            "details": None,
            "request_id": request_id,
            "retryable": False,
        },
    )
