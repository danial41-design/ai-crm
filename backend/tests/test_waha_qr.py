"""Regression tests for WhatsApp QR-session lifecycle."""

from typing import Any

from app.modules.integrations import waha


async def test_phone_check_uses_gows_verified_phone_when_chat_id_is_a_lid(monkeypatch) -> None:
    async def fake_request(*args: Any, **kwargs: Any) -> dict[str, Any]:
        return {
            "numberExists": True,
            "chatId": "123456789@lid",
            "pn": "77015662788@c.us",
        }

    monkeypatch.setattr(waha, "_request", fake_request)
    chat_id = await waha.check_phone_exists(
        waha.WahaConfig(base_url="http://waha:3000", session="org_test"), "api-key", "77015662788"
    )
    assert chat_id == "77015662788@c.us"


async def test_phone_check_uses_verified_requested_number_when_old_gows_omits_pn(monkeypatch) -> None:
    async def fake_request(*args: Any, **kwargs: Any) -> dict[str, Any]:
        return {"numberExists": True, "chatId": "123456789@lid"}

    monkeypatch.setattr(waha, "_request", fake_request)
    chat_id = await waha.check_phone_exists(
        waha.WahaConfig(base_url="http://waha:3000", session="org_test"), "api-key", "77473111837"
    )
    assert chat_id == "77473111837@c.us"


async def test_failed_qr_session_is_recreated_with_authenticated_webhook(
    monkeypatch,
) -> None:
    calls: list[tuple[str, str, dict[str, Any] | None]] = []
    session_reads = 0

    async def fake_request(
        config: waha.WahaConfig,
        api_key: str,
        path: str,
        *,
        method: str = "GET",
        payload: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
        timeout: float = waha.TIMEOUT_SECONDS,
    ) -> Any:
        del config, api_key, params, timeout
        nonlocal session_reads
        calls.append((method, path, payload))
        if method == "GET" and path == "sessions":
            session_reads += 1
            status = "FAILED" if session_reads == 1 else "SCAN_QR_CODE"
            return [{"name": "org_test", "status": status}]
        return {}

    monkeypatch.setattr(waha, "_request", fake_request)
    result = await waha.start_session(
        waha.WahaConfig(base_url="http://waha:3000", session="org_test"),
        "api-key",
        "http://backend:8000/api/v1/integrations/waha/webhook/abc",
        webhook_token="secret-token",
    )

    assert result["status"] == "SCAN_QR_CODE"
    assert ("DELETE", "sessions/org_test", None) in calls
    create = next(call for call in calls if call[0:2] == ("POST", "sessions"))
    assert create[2] == {
        "name": "org_test",
        "config": {
            "webhooks": [
                {
                    "url": "http://backend:8000/api/v1/integrations/waha/webhook/abc",
                    "events": ["message", "session.status"],
                    "customHeaders": [
                        {"name": "X-Webhook-Token", "value": "secret-token"}
                    ],
                }
            ]
        },
        "start": True,
    }


async def test_existing_qr_session_updates_webhook_configuration(monkeypatch) -> None:
    calls: list[tuple[str, str, dict[str, Any] | None]] = []

    async def fake_request(
        config: waha.WahaConfig,
        api_key: str,
        path: str,
        *,
        method: str = "GET",
        payload: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
        timeout: float = waha.TIMEOUT_SECONDS,
    ) -> Any:
        del config, api_key, params, timeout
        calls.append((method, path, payload))
        if method == "GET" and path == "sessions":
            return [{"name": "org_test", "status": "SCAN_QR_CODE"}]
        return {}

    monkeypatch.setattr(waha, "_request", fake_request)
    result = await waha.start_session(
        waha.WahaConfig(base_url="http://waha:3000", session="org_test"),
        "api-key",
        "http://backend:8000/api/v1/integrations/waha/webhook/abc",
        webhook_token="secret-token",
    )

    assert result["status"] == "SCAN_QR_CODE"
    update = next(call for call in calls if call[0] == "PUT")
    assert update[1] == "sessions/org_test"
    assert update[2]["config"]["webhooks"][0]["customHeaders"][0]["name"] == (
        "X-Webhook-Token"
    )
    assert not any(call[0:2] == ("POST", "sessions") for call in calls)
