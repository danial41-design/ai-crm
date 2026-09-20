"""Official Instagram Messaging API transport.

The access token is supplied for each call and is never retained by this module.
Instagram conversations are addressed by the scoped sender id received from a
verified webhook; usernames are display/matching data and are never delivery ids.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import httpx

TIMEOUT_SECONDS = 20.0
GRAPH_ORIGIN = "https://graph.instagram.com"


class InstagramError(RuntimeError):
    """Meta refused a request or returned an unusable response."""


@dataclass(frozen=True, slots=True)
class InstagramConfig:
    account_id: str
    api_version: str = "v25.0"


def _detail(response: httpx.Response) -> str:
    try:
        payload = response.json()
    except ValueError:
        return ""
    if not isinstance(payload, dict):
        return ""
    error = payload.get("error")
    if isinstance(error, dict):
        message = error.get("message")
        if isinstance(message, str):
            return " ".join(message.split())[:300]
    return ""


async def _request(
    config: InstagramConfig,
    access_token: str,
    method: str,
    path: str,
    *,
    json: dict[str, Any] | None = None,
    params: dict[str, str] | None = None,
) -> dict[str, Any]:
    url = f"{GRAPH_ORIGIN}/{config.api_version}/{path.lstrip('/')}"
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT_SECONDS) as client:
            response = await client.request(
                method,
                url,
                headers={"Authorization": f"Bearer {access_token}"},
                json=json,
                params=params,
            )
    except httpx.HTTPError as exc:
        raise InstagramError("Instagram API недоступен") from exc
    if response.status_code >= 400:
        detail = _detail(response)
        suffix = f": {detail}" if detail else ""
        raise InstagramError(f"Instagram API вернул {response.status_code}{suffix}")
    try:
        payload = response.json()
    except ValueError as exc:
        raise InstagramError("Instagram API вернул некорректный ответ") from exc
    if not isinstance(payload, dict):
        raise InstagramError("Instagram API вернул некорректный ответ")
    return payload


async def get_account(config: InstagramConfig, access_token: str) -> dict[str, str]:
    payload = await _request(
        config,
        access_token,
        "GET",
        config.account_id,
        params={"fields": "id,username,name"},
    )
    account_id = str(payload.get("id") or "")
    if account_id != config.account_id:
        raise InstagramError("Токен не принадлежит указанному Instagram-аккаунту")
    return {
        "id": account_id,
        "username": str(payload.get("username") or ""),
        "name": str(payload.get("name") or ""),
    }


async def get_sender_profile(
    config: InstagramConfig, access_token: str, scoped_id: str
) -> dict[str, str]:
    payload = await _request(
        config,
        access_token,
        "GET",
        scoped_id,
        params={"fields": "id,username,name"},
    )
    return {
        "id": str(payload.get("id") or scoped_id),
        "username": str(payload.get("username") or ""),
        "name": str(payload.get("name") or ""),
    }


async def send_text(
    config: InstagramConfig, access_token: str, recipient_id: str, text: str
) -> str:
    payload = await _request(
        config,
        access_token,
        "POST",
        f"{config.account_id}/messages",
        json={"recipient": {"id": recipient_id}, "message": {"text": text}},
    )
    return str(payload.get("message_id") or "")
