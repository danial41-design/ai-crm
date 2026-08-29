import json

import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError

from app.core.config import Settings
from app.core.logging import redact_sensitive_fields
from app.core.metrics import HTTPMetrics
from app.main import app
from app.shared.time import utcnow


def test_structured_log_redaction_is_recursive() -> None:
    event = {
        "event": "authentication_failed",
        "password": "plain-text",
        "headers": {"authorization": "Bearer secret", "x-request-id": "safe"},
        "items": [{"api_key": "secret-key", "entity_id": "safe-id"}],
    }
    redacted = redact_sensitive_fields(None, "info", event)
    assert redacted["password"] == "[REDACTED]"
    assert redacted["headers"] == {
        "authorization": "[REDACTED]",
        "x-request-id": "safe",
    }
    assert redacted["items"] == [{"api_key": "[REDACTED]", "entity_id": "safe-id"}]
    assert "plain-text" not in json.dumps(redacted)
    assert "secret-key" not in json.dumps(redacted)


@pytest.mark.parametrize(
    "secret",
    [
        "development-secret-change-me-123456",
        "local-development-secret-change-before-production-1234",
        "replace-with-at-least-32-random-characters",
    ],
)
def test_production_rejects_development_jwt_secret(secret: str) -> None:
    with pytest.raises(ValidationError):
        Settings(app_env="production", jwt_secret=secret)


def test_metrics_use_bounded_registered_route_labels() -> None:
    metrics = HTTPMetrics()
    metrics.observe("GET", "/api/v1/leads/{lead_id}", 200, 0.125)
    rendered = metrics.render()
    assert 'route="/api/v1/leads/{lead_id}"' in rendered
    assert "crm_http_requests_total" in rendered
    assert "crm_http_request_duration_seconds_sum" in rendered


@pytest.mark.asyncio
async def test_request_correlation_security_headers_and_metrics() -> None:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/health", headers={"x-request-id": "phase-10-test"})
        assert response.status_code == 200
        assert response.headers["x-request-id"] == "phase-10-test"
        assert response.headers["x-content-type-options"] == "nosniff"
        assert response.headers["x-frame-options"] == "DENY"
        assert response.headers["referrer-policy"] == "no-referrer"
        assert response.headers["permissions-policy"] == (
            "camera=(), microphone=(), geolocation=()"
        )

        metrics = await client.get("/metrics")
        assert metrics.status_code == 200
        assert 'route="/health"' in metrics.text


@pytest.mark.asyncio
async def test_pipeline_gauges_use_bounded_state_labels() -> None:
    """Operational series must never carry a tenant, actor or entity identifier."""
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
    from sqlalchemy.pool import StaticPool

    from app.core.pipeline_metrics import collect
    from app.models import Base, Organization, OutboxEvent, OutboxState

    engine = create_async_engine("sqlite+aiosqlite:///:memory:", poolclass=StaticPool)
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    session = async_sessionmaker(engine, expire_on_commit=False)()
    try:
        organization = Organization(
            name="Metrics",
            country="KZ",
            city="Almaty",
            timezone="Asia/Almaty",
            currency="KZT",
            business_type="test",
            settings={},
        )
        session.add(organization)
        await session.flush()
        session.add(
            OutboxEvent(
                organization_id=organization.id,
                event_type="lead.created",
                aggregate_type="lead",
                aggregate_id=organization.id,
                payload={},
                state=OutboxState.PENDING,
                available_at=utcnow(),
            )
        )
        await session.commit()

        rendered = await collect(session)
        assert 'crm_outbox_events{state="PENDING"} 1' in rendered
        assert "crm_outbox_backlog_seconds" in rendered
        assert "crm_pending_actions" in rendered
        assert "crm_ai_executions" in rendered
        assert str(organization.id) not in rendered
        for line in rendered.splitlines():
            if line.startswith("#") or "{" not in line:
                continue
            labels = line[line.index("{") + 1 : line.index("}")]
            assert labels.startswith('state="'), line
    finally:
        await session.close()
        await engine.dispose()


@pytest.mark.asyncio
async def test_metrics_endpoint_degrades_without_the_database(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Monitoring must keep working when the database is exactly what is broken."""
    import app.main as main_module

    def broken() -> object:
        raise RuntimeError("database unreachable")

    monkeypatch.setattr(main_module, "SessionLocal", broken)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/metrics")
    assert response.status_code == 200
    assert "crm_http_requests_total" in response.text
    assert "crm_outbox_events" not in response.text
