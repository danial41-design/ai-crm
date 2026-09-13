from collections.abc import Awaitable, Callable
from time import perf_counter
from uuid import uuid4

import redis.asyncio as redis
import structlog
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import ORJSONResponse
from sqlalchemy import text
from starlette.responses import Response

from app.api.deps import guarded_sections
from app.core.config import settings
from app.core.database import SessionLocal, engine
from app.core.errors import unhandled_error_handler
from app.core.logging import logger
from app.core.metrics import http_metrics, registered_route
from app.core.pipeline_metrics import collect as collect_pipeline_metrics
from app.modules.access.router import router as access_router
from app.modules.ai_agent.router import router as ai_router
from app.modules.alfacrm_people.router import router as alfacrm_people_router
from app.modules.analytics.router import router as analytics_router
from app.modules.auth.router import router as auth_router
from app.modules.automations.router import router as automations_router
from app.modules.calls.router import router as calls_router
from app.modules.csv_import.router import router as csv_import_router
from app.modules.education.router import router as education_router
from app.modules.engine.router import activity_router as autopilot_activity_router
from app.modules.engine.router import router as autopilot_drafts_router
from app.modules.entities.router import router as entities_router
from app.modules.finance.router import router as finance_router
from app.modules.hitl.router import router as hitl_router
from app.modules.integrations.router import router as integrations_router
from app.modules.knowledge.router import router as knowledge_router
from app.modules.leads.router import router as leads_router
from app.modules.lessons.router import router as lessons_router
from app.modules.messages.router import router as messages_router
from app.modules.messages.router import webhook_router as waha_webhook_router
from app.modules.onboarding.router import router as onboarding_router
from app.modules.organizations.router import router as organizations_router
from app.modules.outreach.router import router as outreach_router
from app.modules.passes.router import router as passes_router
from app.modules.pipelines.router import router as pipelines_router
from app.modules.platform_admin.router import router as platform_admin_router
from app.modules.teachers.router import router as teachers_router

# # ZAKAZ_SUBPATH_DEPLOYMENT_V1
app = FastAPI(title=settings.app_name, version="0.1.0", root_path=settings.api_root_path)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def request_context(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    request_id = request.headers.get("x-request-id", str(uuid4()))
    request.state.request_id = request_id
    started_at = perf_counter()
    structlog.contextvars.bind_contextvars(request_id=request_id)
    try:
        response = await call_next(request)
        duration_seconds = perf_counter() - started_at
        response.headers["x-request-id"] = request_id
        response.headers["x-content-type-options"] = "nosniff"
        response.headers["x-frame-options"] = "DENY"
        response.headers["referrer-policy"] = "no-referrer"
        response.headers["permissions-policy"] = "camera=(), microphone=(self), geolocation=()"
        http_metrics.observe(
            request.method,
            registered_route(request),
            response.status_code,
            duration_seconds,
        )
        logger.info(
            "request_completed",
            method=request.method,
            path=request.url.path,
            status_code=response.status_code,
            duration_ms=round(duration_seconds * 1000, 2),
        )
        return response
    finally:
        structlog.contextvars.clear_contextvars()


@app.get("/health", tags=["system"])
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/ready", tags=["system"])
async def readiness() -> Response:
    dependency_status = {"postgres": "unavailable", "redis": "unavailable"}
    try:
        async with engine.connect() as connection:
            await connection.execute(text("SELECT 1"))
        dependency_status["postgres"] = "ok"

        redis_client = redis.Redis.from_url(settings.redis_url)
        try:
            await redis_client.ping()
        finally:
            await redis_client.aclose()
        dependency_status["redis"] = "ok"
    except Exception:
        logger.warning("readiness_check_failed", **dependency_status)
        return ORJSONResponse(
            status_code=503,
            content={"status": "not_ready", **dependency_status},
        )
    return ORJSONResponse(status_code=200, content={"status": "ready", **dependency_status})


@app.get("/metrics", include_in_schema=False)
async def metrics() -> Response:
    """Prometheus exposition: in-process HTTP counters plus pipeline state gauges.

    A database hiccup degrades the scrape to HTTP metrics rather than failing it, so
    monitoring keeps working exactly when it is most needed.
    """
    body = http_metrics.render()
    try:
        async with SessionLocal() as session:
            body += await collect_pipeline_metrics(session)
    except Exception:
        logger.warning("pipeline_metrics_unavailable")
    return Response(body, media_type="text/plain; version=0.0.4")


for router in [
    auth_router,
    organizations_router,
    access_router,
    platform_admin_router,
    onboarding_router,
    csv_import_router,
    calls_router,
    pipelines_router,
    leads_router,
    # Registered before the generic entity routes: those install /automations/{id},
    # which would otherwise swallow /automations/executions.
    automations_router,
    entities_router,
    finance_router,
    passes_router,
    education_router,
    analytics_router,
    ai_router,
    hitl_router,
    integrations_router,
    alfacrm_people_router,
    messages_router,
    waha_webhook_router,
    knowledge_router,
    lessons_router,
    teachers_router,
    outreach_router,
    autopilot_drafts_router,
    autopilot_activity_router,
]:
    # A member whose administrator narrowed them out of a section is refused by
    # the API too, not only by the rail — see `SECTION_ROUTERS`. Routers whose
    # prefix serves no single section are registered unguarded, as before.
    app.include_router(
        router, prefix=settings.api_prefix, dependencies=guarded_sections(router.prefix)
    )

app.add_exception_handler(Exception, unhandled_error_handler)
