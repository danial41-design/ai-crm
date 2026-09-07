"""Tenant-scoped integration registry.

Secrets are handled by reference, never by value. ``credential_ref`` names an
environment variable that the deployment provides, so the API key never enters the
database, an audit row, a tool argument or an API response. The webhook token is the
one secret the CRM issues itself; it is shown once at connect time and stored only as
a hash, exactly like a password.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import secrets
from typing import Any
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.context import ActorContext
from app.models import Integration
from app.modules.integrations.schemas import WahaConnectRequest
from app.modules.integrations.waha import (
    WahaConfig,
    WahaError,
    get_qr_code,
    get_session_details,
    logout_session,
    normalise_base_url,
    start_session,
)
from app.shared.audit import add_audit

WAHA_PROVIDER = "waha"

CONNECTED = "CONNECTED"
DISCONNECTED = "DISCONNECTED"
ERROR = "ERROR"

#: Config keys that describe the connection and are safe to read back.
PUBLIC_CONFIG_KEYS = (
    "base_url", "session", "phone", "push_name",
    "hostname", "email", "last_import_at", "counts",
)


def webhook_path(integration_id: UUID) -> str:
    return f"{settings.api_prefix}/webhooks/waha/{integration_id}"


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def serialize(integration: Integration) -> dict[str, Any]:
    """Build the API shape field by field: dumping ``config`` would leak the token hash."""
    config = integration.config or {}
    return {
        "id": str(integration.id),
        "provider": integration.provider,
        "status": integration.status,
        "credential_ref": integration.credential_ref,
        "config": {
            key: str(config.get(key, ""))
            for key in PUBLIC_CONFIG_KEYS
            if config.get(key) is not None
        },
        "last_error": integration.last_error,
    }


def resolve_secret(credential_ref: str | None) -> str:
    """Dereference ``env:NAME`` into the live secret.

    Only the ``env:`` scheme is accepted, so a stored value can never be interpreted
    as the secret itself even if one were written there by mistake. A missing
    reference or an unset variable is refused rather than quietly falling back to the
    deployment-wide key: that fallback made a misconfigured tenant look healthy while
    it talked to WhatsApp with someone else's credential.
    """
    reference = str(credential_ref or "")
    if not reference.startswith("env:"):
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "INTEGRATION_UNAVAILABLE: the integration has no credential reference",
        )
    value = os.getenv(reference.removeprefix("env:"), "")
    if not value:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "INTEGRATION_UNAVAILABLE: the referenced credential is not set on this deployment",
        )
    return value


async def _load(session: AsyncSession, organization_id: UUID, provider: str) -> Integration | None:
    return (
        await session.execute(
            select(Integration)
            .where(
                Integration.organization_id == organization_id,
                Integration.provider == provider,
            )
            .order_by(Integration.created_at.desc())
        )
    ).scalars().first()


async def list_integrations(session: AsyncSession, actor: ActorContext) -> list[dict[str, Any]]:
    actor.require("integrations.read")
    rows = list(
        (
            await session.execute(
                select(Integration)
                .where(Integration.organization_id == actor.organization_id)
                .order_by(Integration.provider)
            )
        ).scalars()
    )
    for item in rows:
        if item.provider == WAHA_PROVIDER:
            try:
                config = dict(item.config or {})
                base_url = str(config.get("base_url") or settings.waha_base_url)
                session_name = str(
                    config.get("session") or tenant_session_name(actor.organization_id)
                )
                api_key = resolve_secret(item.credential_ref)
                details = await get_session_details(WahaConfig(base_url, session_name), api_key)
                if details.get("ok"):
                    item.status = CONNECTED
                    item.last_error = None
                    if details.get("phone"):
                        config["phone"] = details["phone"]
                        config["push_name"] = details.get("push_name")
                        item.config = config
                elif details.get("status") == "FAILED":
                    item.status = ERROR
                    item.last_error = "Сессия остановлена с ошибкой в WhatsApp"
                    config.pop("phone", None)
                    config.pop("push_name", None)
                    item.config = config
                else:
                    item.status = DISCONNECTED
                    item.last_error = None
                    config.pop("phone", None)
                    config.pop("push_name", None)
                    item.config = config
            except Exception:
                # A transient provider outage is not evidence the channel was unlinked;
                # leave the last known status rather than reporting a false disconnect.
                pass
    await session.commit()
    return [serialize(row) for row in rows]


async def connect_waha(
    session: AsyncSession, actor: ActorContext, data: WahaConnectRequest
) -> dict[str, Any]:
    """Create or re-point the tenant's WAHA integration and issue a webhook token."""
    actor.require("integrations.create")
    try:
        base_url = normalise_base_url(data.base_url)
    except WahaError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from None

    token = secrets.token_urlsafe(32)
    config = {
        "base_url": base_url,
        "session": data.session,
        "webhook_token_hash": _hash_token(token),
        # Inbound webhooks act under the authority of whoever connected the channel,
        # re-resolved on every call — the same rule the automation worker follows.
        "connected_by_membership_id": str(actor.membership_id),
    }

    integration = await _load(session, actor.organization_id, WAHA_PROVIDER)
    action = "integration.update" if integration else "integration.create"
    if integration is None:
        integration = Integration(
            organization_id=actor.organization_id, provider=WAHA_PROVIDER, status=DISCONNECTED
        )
        session.add(integration)
    integration.credential_ref = data.credential_ref
    integration.config = config
    integration.status = DISCONNECTED
    integration.last_error = None
    await session.flush()

    add_audit(
        session,
        actor,
        action=action,
        entity_type="integration",
        entity_id=integration.id,
        old_values=None,
        # The credential reference is a name, not a secret; the token never appears.
        new_values={
            "provider": WAHA_PROVIDER,
            "base_url": base_url,
            "session": data.session,
            "credential_ref": data.credential_ref,
        },
        reason="Connected WhatsApp channel",
    )
    await session.commit()
    await session.refresh(integration)
    return {
        "integration": serialize(integration),
        "webhook_path": webhook_path(integration.id),
        "webhook_token": token,
    }


async def refresh_status(
    session: AsyncSession, actor: ActorContext, integration_id: UUID
) -> dict[str, Any]:
    """Ask the provider whether the channel can actually send, and record the answer."""
    actor.require("integrations.read")
    integration = (
        await session.execute(
            select(Integration).where(
                Integration.id == integration_id,
                Integration.organization_id == actor.organization_id,
            )
        )
    ).scalar_one_or_none()
    if integration is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Integration not found")

    config = dict(integration.config or {})
    try:
        api_key = resolve_secret(integration.credential_ref)
        base_url = str(config.get("base_url") or settings.waha_base_url)
        session_name = str(config.get("session") or tenant_session_name(actor.organization_id))
        details = await get_session_details(
            WahaConfig(base_url, session_name),
            api_key,
        )
        if details.get("ok"):
            integration.status = CONNECTED
            integration.last_error = None
            if details.get("phone"):
                config["phone"] = details["phone"]
                config["push_name"] = details.get("push_name")
                integration.config = config
        else:
            integration.status = DISCONNECTED
            integration.last_error = f"Статус сессии: {details.get('status')}"
    except (WahaError, HTTPException) as exc:
        integration.status = ERROR
        integration.last_error = exc.detail if isinstance(exc, HTTPException) else str(exc)
    await session.commit()
    await session.refresh(integration)
    return serialize(integration)


async def disconnect(session: AsyncSession, actor: ActorContext, integration_id: UUID) -> None:
    actor.require("integrations.delete")
    integration = (
        await session.execute(
            select(Integration).where(
                Integration.id == integration_id,
                Integration.organization_id == actor.organization_id,
            )
        )
    ).scalar_one_or_none()
    if integration is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Integration not found")

    # Logout and stop the WAHA session cleanly
    try:
        config = dict(integration.config or {})
        base_url = str(config.get("base_url") or settings.waha_base_url)
        session_name = str(config.get("session") or tenant_session_name(actor.organization_id))
        api_key = resolve_secret(integration.credential_ref)
        await logout_session(WahaConfig(base_url, session_name), api_key)
    except Exception:
        pass

    add_audit(
        session,
        actor,
        action="integration.delete",
        entity_type="integration",
        entity_id=integration.id,
        old_values={"provider": integration.provider},
        new_values=None,
        reason="Disconnected channel",
    )
    await session.delete(integration)
    await session.commit()


async def require_waha(
    session: AsyncSession, organization_id: UUID
) -> tuple[Integration, WahaConfig, str]:
    """Resolve the tenant's send-capable WhatsApp channel, or refuse with a clear reason."""
    integration = await _load(session, organization_id, WAHA_PROVIDER)
    if integration is None:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "INTEGRATION_UNAVAILABLE: connect a WhatsApp channel first",
        )
    config = integration.config or {}
    api_key = resolve_secret(integration.credential_ref)
    return (
        integration,
        WahaConfig(
            str(config.get("base_url") or settings.waha_base_url),
            str(config.get("session") or tenant_session_name(organization_id)),
        ),
        api_key,
    )


async def authenticate_webhook(
    session: AsyncSession, integration_id: UUID, token: str | None
) -> Integration:
    """Authenticate an inbound webhook by integration id plus bearer token.

    A wrong or missing token yields 404 rather than 403: an attacker probing ids must
    not be able to tell an existing integration from a missing one.
    """
    integration = (
        await session.execute(select(Integration).where(Integration.id == integration_id))
    ).scalar_one_or_none()
    expected = str((integration.config or {}).get("webhook_token_hash", "")) if integration else ""
    supplied = _hash_token(token) if token else ""
    if not integration or not expected or not hmac.compare_digest(expected, supplied):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown webhook")
    return integration


def tenant_session_name(organization_id: UUID) -> str:
    return f"org_{organization_id.hex}"


async def start_qr_session(
    session: AsyncSession, actor: ActorContext, force_restart: bool = False
) -> dict[str, Any]:
    actor.require("integrations.create")
    base_url = normalise_base_url(settings.waha_base_url)
    session_name = tenant_session_name(actor.organization_id)
    api_key = settings.waha_api_key or os.getenv("WAHA_API_KEY", "")

    integration = await _load(session, actor.organization_id, WAHA_PROVIDER)
    if integration is None:
        integration = Integration(
            organization_id=actor.organization_id, provider=WAHA_PROVIDER, status=DISCONNECTED
        )
        session.add(integration)
        await session.flush()

    token = secrets.token_urlsafe(32)
    config = {
        "base_url": base_url,
        "session": session_name,
        "webhook_token_hash": _hash_token(token),
        "connected_by_membership_id": str(actor.membership_id),
    }
    integration.credential_ref = "env:WAHA_API_KEY"
    integration.config = config
    integration.status = DISCONNECTED
    integration.last_error = None
    await session.commit()
    await session.refresh(integration)

    internal_host = os.getenv("BACKEND_INTERNAL_URL", settings.backend_internal_url)
    webhook_url = f"{internal_host}{webhook_path(integration.id)}"

    config_obj = WahaConfig(base_url=base_url, session=session_name)
    try:
        status_info = await start_session(
            config_obj,
            api_key,
            webhook_url,
            webhook_token=token,
            force_restart=force_restart,
        )
    except WahaError as exc:
        integration.status = ERROR
        integration.last_error = str(exc)
        await session.commit()
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from None

    return {
        "integration": serialize(integration),
        "session": session_name,
        "status": status_info.get("status", "STARTING"),
    }


async def fetch_qr_code(
    session: AsyncSession, actor: ActorContext
) -> dict[str, Any]:
    actor.require("integrations.read")
    base_url = normalise_base_url(settings.waha_base_url)
    session_name = tenant_session_name(actor.organization_id)
    api_key = settings.waha_api_key or os.getenv("WAHA_API_KEY", "")
    config_obj = WahaConfig(base_url=base_url, session=session_name)

    details = await get_session_details(config_obj, api_key)
    provider_status = str(details.get("status") or "NOT_FOUND").upper()
    if provider_status in {"STARTING", "STOPPED"}:
        return {
            "session": session_name,
            "qr_image": None,
            "status": provider_status,
        }
    if provider_status != "SCAN_QR_CODE":
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"QR_NOT_READY: WhatsApp session is {provider_status}; restart QR generation",
        )
    try:
        qr_info = await get_qr_code(config_obj, api_key)
    except WahaError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from None
    return {
        "session": session_name,
        "qr_image": qr_info.get("qr_image"),
        "status": "SCAN_QR_CODE",
    }


async def check_qr_session_status(
    session: AsyncSession, actor: ActorContext
) -> dict[str, Any]:
    actor.require("integrations.read")
    base_url = normalise_base_url(settings.waha_base_url)
    session_name = tenant_session_name(actor.organization_id)
    api_key = settings.waha_api_key or os.getenv("WAHA_API_KEY", "")
    config_obj = WahaConfig(base_url=base_url, session=session_name)

    details = await get_session_details(config_obj, api_key)
    integration = await _load(session, actor.organization_id, WAHA_PROVIDER)

    if integration:
        if details.get("ok"):
            integration.status = CONNECTED
            integration.last_error = None
            if details.get("phone"):
                config = dict(integration.config or {})
                config["phone"] = details["phone"]
                config["push_name"] = details.get("push_name")
                integration.config = config
        elif details.get("status") == "FAILED":
            # WAHA stopped the session itself; surfacing this as merely "not connected"
            # would hide that it needs re-linking rather than just waiting.
            integration.status = ERROR
            integration.last_error = "Сессия остановлена с ошибкой в WhatsApp"
            config = dict(integration.config or {})
            config.pop("phone", None)
            config.pop("push_name", None)
            integration.config = config
        else:
            integration.status = DISCONNECTED
            integration.last_error = None
            config = dict(integration.config or {})
            config.pop("phone", None)
            config.pop("push_name", None)
            integration.config = config
        await session.commit()
        await session.refresh(integration)

    return {
        "status": details.get("status", "NOT_FOUND"),
        "ok": details.get("ok", False),
        "phone": details.get("phone"),
        "push_name": details.get("push_name"),
        "integration": serialize(integration) if integration else None,
    }


async def logout_qr_session(
    session: AsyncSession, actor: ActorContext
) -> dict[str, Any]:
    actor.require("integrations.delete")
    base_url = normalise_base_url(settings.waha_base_url)
    session_name = tenant_session_name(actor.organization_id)
    api_key = settings.waha_api_key or os.getenv("WAHA_API_KEY", "")
    config_obj = WahaConfig(base_url=base_url, session=session_name)

    await logout_session(config_obj, api_key)
    integration = await _load(session, actor.organization_id, WAHA_PROVIDER)
    if integration:
        integration.status = DISCONNECTED
        config = dict(integration.config or {})
        config.pop("phone", None)
        config.pop("push_name", None)
        integration.config = config
        await session.commit()
        await session.refresh(integration)

    return {
        "status": "DISCONNECTED",
        "ok": False,
        "integration": serialize(integration) if integration else None,
    }
