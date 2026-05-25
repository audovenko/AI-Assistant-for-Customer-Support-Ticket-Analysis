from __future__ import annotations

from typing import Any

import httpx

from moderator_client.config import DEFAULT_BACKEND_URL, REQUEST_TIMEOUT_SECONDS


class BackendError(RuntimeError):
    pass


def normalize_backend_url(raw: str | None) -> str:
    value = (raw or DEFAULT_BACKEND_URL).strip().rstrip("/")
    if not value:
        return DEFAULT_BACKEND_URL
    if not value.startswith(("http://", "https://")):
        return f"http://{value}"
    return value


def auth_headers(token: str | None) -> dict[str, str]:
    if not token:
        return {}
    return {"Authorization": f"Bearer {token}"}


def read_error(response: httpx.Response) -> str:
    try:
        payload = response.json()
    except Exception:
        return response.text or f"HTTP {response.status_code}"
    detail = payload.get("detail", payload) if isinstance(payload, dict) else payload
    if isinstance(detail, list):
        return "; ".join(str(item) for item in detail)
    return str(detail)


class BackendClient:
    def __init__(self, base_url: str, token: str | None = None):
        self.base_url = normalize_backend_url(base_url)
        self.token = token

    def request(
            self,
            method: str,
            path: str,
            *,
            params: dict[str, Any] | None = None,
            json_body: dict[str, Any] | None = None,
            token: str | None = None,
    ) -> dict[str, Any]:
        url = f"{self.base_url}{path}"
        active_token = self.token if token is None else token
        try:
            with httpx.Client(timeout=REQUEST_TIMEOUT_SECONDS, follow_redirects=True) as client:
                response = client.request(
                    method,
                    url,
                    params=params,
                    json=json_body,
                    headers=auth_headers(active_token),
                )
        except httpx.RequestError as exc:
            raise BackendError(f"Backend недоступен: {exc}") from exc

        if response.status_code >= 400:
            raise BackendError(f"{response.status_code}: {read_error(response)}")
        if not response.content:
            return {}
        try:
            return response.json()
        except ValueError as exc:
            raise BackendError(f"Backend вернул не-JSON ответ: {response.text[:300]}") from exc

    def login(self, email: str, password: str) -> str:
        payload = self.request(
            "POST",
            "/auth/login",
            json_body={"email": email.strip(), "password": password},
            token="",
        )
        return str(payload["access_token"])

    def me(self) -> dict[str, Any]:
        return self.request("GET", "/auth/me")

    def tickets(self, params: dict[str, Any]) -> list[dict[str, Any]]:
        return list(self.request("GET", "/tickets", params=params).get("items") or [])

    def moderation_stats(self, days: int = 30) -> dict[str, Any]:
        return self.request("GET", "/stats/moderation", params={"days": int(days or 0)})

    def departments(self, active_only: bool = True) -> list[dict[str, Any]]:
        params = {"active_only": active_only}
        return list(self.request("GET", "/departments", params=params).get("items") or [])

    def agent_card(self, ticket_id: str) -> dict[str, Any]:
        return self.request("GET", f"/tickets/{ticket_id}/agent-card")

    def messages(self, ticket_id: str) -> list[dict[str, Any]]:
        return list(self.request("GET", f"/tickets/{ticket_id}/messages").get("items") or [])

    def email_deliveries(self, ticket_id: str) -> list[dict[str, Any]]:
        return list(self.request("GET", f"/tickets/{ticket_id}/email-deliveries").get("items") or [])

    def assign(self, ticket_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        return self.request("PATCH", f"/tickets/{ticket_id}/assign", json_body=payload)

    def post_message(self, ticket_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        return self.request("POST", f"/tickets/{ticket_id}/messages", json_body=payload)

    def change_status(self, ticket_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        return self.request("PATCH", f"/tickets/{ticket_id}/status", json_body=payload)

    def escalate(self, ticket_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        return self.request("POST", f"/tickets/{ticket_id}/escalate", json_body=payload)


def require_token(token: str | None) -> str:
    if not token:
        raise BackendError("Сначала выполните вход через /auth/login.")
    return token


def make_client(base_url: str, token: str | None = None) -> BackendClient:
    return BackendClient(base_url, token=token)
