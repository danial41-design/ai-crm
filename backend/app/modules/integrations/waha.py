"""WAHA (WhatsApp HTTP API) transport.

The CRM needs a handful of operations from WAHA: ask whether a session can send,
read a chat's history, and send a message as text or as a file. The API key is passed
per call and never held on a module or dataclass, so it cannot end up in a repr, a
traceback frame or a log line.

Two invariants are carried over from the clients-cco integration because both were
learned from real delivery failures:

* HTTP 201 means WAHA accepted the request, not that WhatsApp delivered it. The
  session is therefore checked immediately before every send.
* An opaque WhatsApp LID is never an authorised delivery target. Only a
  phone-backed chat id may be addressed, so a mis-resolved sender cannot cause a
  message to be delivered to the wrong person.
"""

from __future__ import annotations

import re
from base64 import b64encode
from dataclasses import dataclass
from datetime import UTC, datetime
from ipaddress import ip_address
from typing import Any
from urllib.parse import quote, urlparse

import httpx

TIMEOUT_SECONDS = 20.0
#: Uploading tens of megabytes through WAHA to WhatsApp is not a 20-second operation.
FILE_TIMEOUT_SECONDS = 180.0

#: WhatsApp accepts 8..15 significant digits; anything else is not a reachable number.
_DIGITS = re.compile(r"\D+")

#: Chat-id domains whose local part really is a phone number. `@lid` is deliberately
#: absent: it is an opaque account id, not a number anyone can be identified by.
PHONE_DOMAINS = frozenset({"c.us", "s.whatsapp.net"})


class WahaError(RuntimeError):
    """WAHA refused the request, or could not be reached at all."""


def _error_detail(response: httpx.Response) -> str:
    """Return a bounded provider explanation without echoing request secrets."""
    try:
        payload = response.json()
    except ValueError:
        return ""
    if isinstance(payload, dict):
        detail = payload.get("message") or payload.get("error") or payload.get("detail")
        if isinstance(detail, str):
            return " ".join(detail.split())[:300]
    return ""


@dataclass(frozen=True, slots=True)
class WahaConfig:
    """Non-secret connection settings. The API key is deliberately not a field."""

    base_url: str
    session: str


def normalise_base_url(raw: str) -> str:
    """Validate an operator-supplied WAHA URL before the server will call it.

    Only the cloud metadata range is refused: WAHA is normally reached over a private
    network or a container hostname, so blocking private ranges outright would break
    every realistic deployment. The metadata endpoint has no legitimate use here and
    is the one address whose exposure turns this into a credential-theft primitive.
    """
    parsed = urlparse(raw.strip())
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise WahaError("The WAHA base URL must be an http(s) URL")
    try:
        host = ip_address(parsed.hostname)
    except ValueError:
        host = None
    if host is not None and (host.is_link_local or host.is_reserved):
        raise WahaError("The WAHA base URL must not point at a link-local address")
    return raw.strip().rstrip("/")


def chat_id_for_phone(phone: str | None) -> str:
    """Turn a CRM phone number into a phone-backed WhatsApp chat id."""
    digits = _DIGITS.sub("", phone or "")
    if not 8 <= len(digits) <= 15:
        raise WahaError("The contact has no WhatsApp-reachable phone number")
    return f"{digits}@c.us"


def phone_digits(phone: str | None) -> str:
    """Return a WhatsApp-safe phone number without formatting characters."""
    digits = _DIGITS.sub("", phone or "")
    return digits if 8 <= len(digits) <= 15 else ""


async def check_phone_exists(config: WahaConfig, api_key: str, phone: str) -> str | None:
    """Return WAHA's canonical chat id when ``phone`` is on WhatsApp.

    This must run before a first cold message.  WAHA can return a corrected chat id
    for country-specific numbering rules, while a failed check is distinct from an
    unavailable WAHA session and must never cause a lead to be deleted.
    """
    digits = phone_digits(phone)
    if not digits:
        return None
    result = await _request(
        config,
        api_key,
        "contacts/check-exists",
        params={"session": config.session, "phone": digits},
    )
    if not isinstance(result, dict) or not isinstance(result.get("numberExists"), bool):
        raise WahaError("WAHA returned an invalid phone-check response")
    if not result["numberExists"]:
        return None
    chat_id = str(result.get("chatId") or "").strip()
    if phone_from_chat_id(chat_id):
        return chat_id
    # GOWS 2026.8+ can confirm the number but return a LID as ``chatId``.
    # Its ``pn`` is the verified phone identity; never send to an opaque LID.
    verified_phone = phone_from_chat_id(str(result.get("pn") or "")) or phone_digits(
        str(result.get("pn") or "")
    )
    if verified_phone:
        return chat_id_for_phone(verified_phone)
    # Older GOWS releases sometimes report only ``numberExists: true`` and
    # omit both a phone chat id and ``pn``. The number was just verified by the
    # authenticated WAHA session, so the original phone-backed id is a safe
    # delivery target (unlike the opaque LID returned by newer releases).
    return chat_id_for_phone(digits)


def phone_from_chat_id(chat_id: str) -> str:
    """Inverse of :func:`chat_id_for_phone`; empty when the id is not phone-backed.

    The domain is what decides. A WhatsApp LID is an opaque account id that happens to
    look like a phone number, so stripping the domain and trusting the digits would let
    an inbound LID be matched against a real contact's phone — attributing a stranger's
    message to that client, and letting an operator reply to the wrong person.
    """
    local, separator, domain = str(chat_id or "").strip().partition("@")
    if not separator or domain.casefold() not in PHONE_DOMAINS:
        return ""
    digits = _DIGITS.sub("", local)
    return digits if 8 <= len(digits) <= 15 else ""


async def resolve_phone_chat_id(config: WahaConfig, api_key: str, chat_id: str) -> str:
    """Resolve a modern WhatsApp LID to a phone-backed chat id through WAHA.

    LID digits are opaque and must never be treated as a phone number directly.  WAHA
    owns the authenticated WhatsApp session and exposes its verified LID-to-PN map, so
    only a phone id returned by that endpoint is accepted here.
    """
    candidate = str(chat_id or "").strip()
    if not candidate.casefold().endswith("@lid"):
        return candidate if phone_from_chat_id(candidate) else ""

    mapping = await _request(
        config,
        api_key,
        f"{quote(config.session, safe='')}/lids/{quote(candidate, safe='')}",
    )
    if not isinstance(mapping, dict):
        return ""
    phone_chat_id = str(mapping.get("pn") or "").strip()
    return phone_chat_id if phone_from_chat_id(phone_chat_id) else ""


async def _request(
    config: WahaConfig,
    api_key: str,
    path: str,
    *,
    method: str = "GET",
    payload: dict[str, Any] | None = None,
    params: dict[str, Any] | None = None,
    timeout: float = TIMEOUT_SECONDS,
) -> Any:
    """Call one WAHA endpoint, collapsing transport failures into one safe error."""
    url = f"{config.base_url}/api/{path.lstrip('/')}"
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["X-Api-Key"] = api_key
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            response = await client.request(
                method, url, json=payload, params=params, headers=headers
            )
    except httpx.HTTPError as exc:
        # The exception text can echo the request; only the class name is safe to keep.
        raise WahaError(f"WhatsApp is unreachable ({type(exc).__name__})") from None
    if response.status_code == 204 or not response.content:
        return {}
    if response.status_code >= 400:
        detail = _error_detail(response)
        suffix = f": {detail}" if detail else ""
        raise WahaError(f"WAHA returned {response.status_code}{suffix}")
    try:
        return response.json()
    except ValueError:
        raise WahaError("WAHA returned a malformed response") from None


async def session_status(config: WahaConfig, api_key: str) -> dict[str, Any]:
    """Report whether the configured session is able to send right now."""
    rows = await _request(config, api_key, "sessions")
    if not isinstance(rows, list):
        raise WahaError("WAHA returned an unexpected session list")
    row = next(
        (
            item
            for item in rows
            if isinstance(item, dict) and str(item.get("name", "")).strip() == config.session
        ),
        None,
    )
    status = str((row or {}).get("status") or (row or {}).get("state") or "NOT_FOUND").upper()
    # The linked number, when WAHA reports one. Read through `phone_from_chat_id` so a
    # LID-shaped identity yields nothing rather than a plausible-looking wrong number.
    me = (row or {}).get("me")
    identity = str((me or {}).get("id") or "") if isinstance(me, dict) else ""
    phone = phone_from_chat_id(identity) if identity else ""
    return {
        "ok": status == "WORKING",
        "status": status,
        "session": config.session,
        "phone": phone or None,
    }


async def get_session_details(config: WahaConfig, api_key: str) -> dict[str, Any]:
    """Get rich session details including phone number and connection status."""
    rows = await _request(config, api_key, "sessions")
    if not isinstance(rows, list):
        raise WahaError("WAHA returned an unexpected session list")
    row = next(
        (
            item
            for item in rows
            if isinstance(item, dict) and str(item.get("name", "")).strip() == config.session
        ),
        None,
    )
    if not row:
        return {"status": "NOT_FOUND", "ok": False, "phone": None, "session": config.session}

    status_str = str(row.get("status") or row.get("state") or "NOT_FOUND").upper()
    me = row.get("me") if isinstance(row.get("me"), dict) else {}
    phone = phone_from_chat_id(me.get("id") or "") if me else None
    push_name = me.get("pushName") if me else None

    return {
        "status": status_str,
        "ok": status_str == "WORKING",
        "session": config.session,
        "phone": phone,
        "push_name": push_name,
    }


async def start_session(
    config: WahaConfig,
    api_key: str,
    webhook_url: str | None = None,
    webhook_token: str | None = None,
    force_restart: bool = False,
) -> dict[str, Any]:
    """Create a QR session, recovering expired/failed sessions when necessary."""
    if force_restart:
        await logout_session(config, api_key)

    webhook = (
        {
            "url": webhook_url,
            # `message.any` duplicates `message` on current WAHA releases.
            "events": ["message", "session.status"],
            "customHeaders": (
                [{"name": "X-Webhook-Token", "value": webhook_token}]
                if webhook_token
                else []
            ),
        }
        if webhook_url
        else None
    )
    session_config: dict[str, Any] = {"webhooks": [webhook] if webhook else []}
    if not force_restart:
        try:
            status_info = await session_status(config, api_key)
            current_status = str(status_info.get("status") or "NOT_FOUND").upper()
            if current_status == "FAILED":
                # Starting a failed WEBJS object is a no-op. Remove the expired QR
                # session first so WAHA can create a new browser and QR code.
                await logout_session(config, api_key)
            elif current_status != "NOT_FOUND":
                if webhook_url:
                    # Repair old localhost webhooks and add the authentication header.
                    # Best effort: some WAHA builds refuse PUT on a running session, and
                    # failing here would block a session that is otherwise usable.
                    try:
                        await _request(
                            config,
                            api_key,
                            f"sessions/{quote(config.session, safe='')}",
                            method="PUT",
                            payload={"config": session_config},
                        )
                    except WahaError:
                        pass
                if current_status in {"WORKING", "SCAN_QR_CODE", "STARTING"}:
                    return await session_status(config, api_key)
            if current_status == "STOPPED":
                await _request(
                    config,
                    api_key,
                    f"sessions/{quote(config.session, safe='')}/start",
                    method="POST",
                )
                return await session_status(config, api_key)
        except WahaError:
            pass

    payload: dict[str, Any] = {
        "name": config.session,
        "config": session_config,
        "start": True,
    }
    try:
        await _request(config, api_key, "sessions", method="POST", payload=payload)
    except WahaError:
        try:
            await _request(
                config,
                api_key,
                f"sessions/{quote(config.session, safe='')}/start",
                method="POST",
            )
        except WahaError:
            pass
    return await session_status(config, api_key)


async def get_qr_code(config: WahaConfig, api_key: str) -> dict[str, Any]:
    """Retrieve the authentication QR code as a base64 data URL."""
    url = f"{config.base_url}/api/{quote(config.session, safe='')}/auth/qr"
    headers = {"Accept": "image/png, application/json"}
    if api_key:
        headers["X-Api-Key"] = api_key
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            response = await client.get(url, headers=headers)
            if response.status_code == 404:
                encoded_session = quote(config.session, safe="")
                screenshot_url = f"{config.base_url}/api/screenshot?session={encoded_session}"
                response = await client.get(screenshot_url, headers=headers)
            if response.status_code >= 400:
                provider_status = ""
                try:
                    failure = response.json()
                    if isinstance(failure, dict):
                        provider_status = str(failure.get("status") or "").upper()
                except ValueError:
                    pass
                suffix = f" ({provider_status})" if provider_status else ""
                raise WahaError(
                    f"QR code is not ready: WAHA returned {response.status_code}{suffix}"
                )

            content_type = response.headers.get("content-type", "")
            if "image" in content_type:
                encoded = b64encode(response.content).decode("ascii")
                return {"qr_image": f"data:image/png;base64,{encoded}", "format": "image"}

            try:
                data = response.json()
                if isinstance(data, dict):
                    raw_val = data.get("data") or data.get("value") or data.get("qr")
                    if raw_val:
                        val_str = str(raw_val)
                        if not val_str.startswith("data:image"):
                            val_str = f"data:image/png;base64,{val_str}"
                        return {"qr_image": val_str, "format": "image"}
            except Exception:
                pass

            encoded = b64encode(response.content).decode("ascii")
            return {"qr_image": f"data:image/png;base64,{encoded}", "format": "image"}
    except httpx.HTTPError as exc:
        raise WahaError(f"WhatsApp is unreachable ({type(exc).__name__})") from None


async def logout_session(config: WahaConfig, api_key: str) -> None:
    """Logout, stop and fully remove the session from WAHA."""
    try:
        await _request(
            config,
            api_key,
            f"sessions/{quote(config.session, safe='')}/logout",
            method="POST",
        )
    except WahaError:
        pass
    try:
        await _request(
            config,
            api_key,
            f"sessions/{quote(config.session, safe='')}/stop",
            method="POST",
        )
    except WahaError:
        pass
    try:
        await _request(
            config,
            api_key,
            f"sessions/{quote(config.session, safe='')}",
            method="DELETE",
        )
    except WahaError:
        pass


def _message_id(row: dict[str, Any]) -> str:
    identifier: Any = row.get("id") or row.get("messageId")
    if isinstance(identifier, dict):
        identifier = identifier.get("_serialized") or identifier.get("id")
    if identifier:
        return str(identifier).strip()
    nested = row.get("_data")
    raw: dict[str, Any] = nested if isinstance(nested, dict) else {}
    identifier = raw.get("id")
    if isinstance(identifier, dict):
        identifier = identifier.get("_serialized") or identifier.get("id")
    return str(identifier or "").strip()


def _message_time(row: dict[str, Any]) -> datetime | None:
    raw: Any = (
        row.get("timestamp")
        or row.get("messageTimestamp")
        or row.get("createdAt")
        or row.get("created_at")
    )
    try:
        value = float(raw)
        if value > 100_000_000_000:
            value /= 1000
        return datetime.fromtimestamp(value, tz=UTC)
    except (TypeError, ValueError, OSError):
        try:
            return datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        except ValueError:
            return None


async def fetch_chat_history(
    config: WahaConfig, api_key: str, chat_id: str, *, limit: int = 300
) -> list[dict[str, Any]]:
    """Return a normalized provider history, including phone-originated replies.

    WAHA accepts a phone-backed chat id here even when the live conversation uses an
    opaque LID. This is the same history lookup used by clients-cco, while keeping CRM
    contact identity anchored to its verified phone number.
    """
    raw_rows = await _request(
        config,
        api_key,
        "messages",
        params={
            "chatId": chat_id,
            "limit": max(1, min(int(limit), 300)),
            "session": config.session,
        },
    )
    if isinstance(raw_rows, dict):
        raw_rows = raw_rows.get("messages") or raw_rows.get("data") or []
    if not isinstance(raw_rows, list):
        raise WahaError("WAHA returned an unexpected message history")

    history: list[dict[str, Any]] = []
    for candidate in raw_rows:
        if not isinstance(candidate, dict):
            continue
        nested = candidate.get("_data")
        raw: dict[str, Any] = nested if isinstance(nested, dict) else {}
        ack: Any = candidate.get("ack") if candidate.get("ack") is not None else raw.get("ack")
        try:
            failed_ack = int(ack) < 0
        except (TypeError, ValueError):
            failed_ack = False
        if (
            candidate.get("isSendFailure")
            or raw.get("isSendFailure")
            or str(candidate.get("ackName") or raw.get("ackName") or "").upper() == "ERROR"
            or failed_ack
        ):
            continue
        body = str(candidate.get("body") or candidate.get("text") or "").strip()
        has_media = bool(
            candidate.get("hasMedia")
            or candidate.get("media")
            or candidate.get("mediaUrl")
            or candidate.get("media_url")
            or candidate.get("mimetype")
        )
        identifier = _message_id(candidate)
        occurred_at = _message_time(candidate)
        if not identifier or (not body and not has_media) or occurred_at is None:
            continue
        history.append(
            {
                "external_id": identifier,
                "direction": "OUT" if candidate.get("fromMe") else "IN",
                "body": body or "[Медиа или вложение]",
                "occurred_at": occurred_at,
            }
        )
    history.sort(key=lambda item: (item["occurred_at"], item["external_id"]))
    return history[-max(1, min(int(limit), 300)) :]


async def send_file(
    config: WahaConfig,
    api_key: str,
    chat_id: str,
    *,
    payload: bytes,
    filename: str,
    mimetype: str,
    caption: str = "",
) -> str:
    """Send one file and return the WAHA message id.

    A file obeys exactly the same delivery rules as text - no opaque LID target, and a
    session re-checked immediately before the send - because a document delivered to the
    wrong person is worse than a message, not better.

    WAHA takes the bytes base64-encoded in the JSON body rather than as multipart, so
    the caller must have already enforced a size limit: this function would otherwise
    turn a 60 MB upload into an 80 MB request body.
    """
    if "@lid" in chat_id.casefold():
        raise WahaError("Refusing to send to an opaque WhatsApp id without a phone number")
    if not payload:
        raise WahaError("Refusing to send an empty file")
    state = await session_status(config, api_key)
    if not state["ok"]:
        raise WahaError(f"WhatsApp session '{config.session}' is not ready ({state['status']})")

    delivery = await _request(
        config,
        api_key,
        "sendFile",
        method="POST",
        timeout=FILE_TIMEOUT_SECONDS,
        payload={
            "session": config.session,
            "chatId": chat_id,
            "caption": caption or "",
            "file": {
                "mimetype": mimetype or "application/octet-stream",
                "filename": filename or "file",
                "data": b64encode(payload).decode("ascii"),
            },
        },
    )
    if isinstance(delivery, dict):
        nested = delivery.get("_data")
        raw: dict[str, Any] = nested if isinstance(nested, dict) else {}
        if delivery.get("isSendFailure") or raw.get("isSendFailure"):
            raise WahaError("WAHA reported the file as undelivered")
        identifier: Any = delivery.get("id")
        if isinstance(identifier, dict):
            identifier = identifier.get("_serialized") or identifier.get("id")
        if identifier:
            return str(identifier)
    return ""


async def send_text(config: WahaConfig, api_key: str, chat_id: str, text: str) -> str:
    """Send one message and return the WAHA message id.

    The session is re-checked here rather than trusted from an earlier call: a session
    can drop between the operator opening the chat and pressing send.
    """
    if "@lid" in chat_id.casefold():
        raise WahaError("Refusing to send to an opaque WhatsApp id without a phone number")
    state = await session_status(config, api_key)
    if not state["ok"]:
        raise WahaError(f"WhatsApp session '{config.session}' is not ready ({state['status']})")

    delivery = await _request(
        config,
        api_key,
        "sendText",
        method="POST",
        payload={"session": config.session, "chatId": chat_id, "text": text},
    )
    if isinstance(delivery, dict):
        nested = delivery.get("_data")
        raw: dict[str, Any] = nested if isinstance(nested, dict) else {}
        if delivery.get("isSendFailure") or raw.get("isSendFailure"):
            raise WahaError("WAHA reported the message as undelivered")
        identifier: Any = delivery.get("id")
        if isinstance(identifier, dict):
            identifier = identifier.get("_serialized") or identifier.get("id")
        if identifier:
            return str(identifier)
    return ""


MAX_MEDIA_BYTES = 25 * 1024 * 1024
_LOCAL_WAHA_MEDIA_HOSTS = frozenset({"localhost", "127.0.0.1", "0.0.0.0", "waha"})


def extract_media(payload: dict[str, Any]) -> tuple[str, str] | None:
    """Return (url, mimetype) for a webhook message that carries media, else None."""
    if not payload.get("hasMedia"):
        return None
    media = payload.get("media")
    nested = media if isinstance(media, dict) else {}
    url = str(
        nested.get("url") or payload.get("mediaUrl") or payload.get("media_url") or ""
    ).strip()
    mimetype = str(nested.get("mimetype") or payload.get("mimetype") or "").strip()
    if not url:
        return None
    return url, mimetype


async def download_media(config: WahaConfig, api_key: str, url: str) -> tuple[bytes, str]:
    """Fetch one media file safely."""
    base = urlparse(config.base_url)
    resolved = url if "://" in url else f"{config.base_url}/{url.lstrip('/')}"
    parsed = urlparse(resolved)
    if (parsed.scheme, parsed.hostname, parsed.port) != (base.scheme, base.hostname, base.port):
        # WAHA can put its own browser-facing ``localhost`` URL into a webhook.
        # From the backend container that address points back to the backend, not
        # WAHA. It is still safe to accept only these known WAHA aliases and replace
        # their origin with the configured internal service URL; every other origin
        # remains rejected to keep this from becoming an SSRF endpoint.
        if parsed.hostname not in _LOCAL_WAHA_MEDIA_HOSTS:
            raise WahaError("Refusing to download media from an untrusted origin")
        resolved = base._replace(
            path=parsed.path,
            params=parsed.params,
            query=parsed.query,
            fragment="",
        ).geturl()

    headers = {"X-Api-Key": api_key} if api_key else {}
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT_SECONDS) as client:
            async with client.stream("GET", resolved, headers=headers) as response:
                if response.status_code >= 400:
                    raise WahaError(f"WAHA returned {response.status_code} for the media file")
                chunks: list[bytes] = []
                total = 0
                async for chunk in response.aiter_bytes():
                    total += len(chunk)
                    if total > MAX_MEDIA_BYTES:
                        raise WahaError("Media file exceeds the size limit")
                    chunks.append(chunk)
                content_type = response.headers.get("content-type", "")
    except httpx.HTTPError as exc:
        raise WahaError(f"WhatsApp media is unreachable ({type(exc).__name__})") from None
    return b"".join(chunks), content_type
