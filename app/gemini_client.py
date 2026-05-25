from __future__ import annotations

import json
import os
import re
import time
import uuid
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

import httpx
from dotenv import load_dotenv
from openai import OpenAI

DEFAULT_GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"
DEFAULT_GEMINI_MODELS = ("gemini-2.5-flash", "gemini-2.5-flash-lite", "gemini-2.0-flash")
DEFAULT_GIGACHAT_AUTH_URL = "https://ngw.devices.sberbank.ru:9443/api/v2/oauth"
DEFAULT_GIGACHAT_BASE_URL = "https://gigachat.devices.sberbank.ru/api/v1"
DEFAULT_GIGACHAT_SCOPE = "GIGACHAT_API_PERS"
DEFAULT_GIGACHAT_MODEL = "GigaChat-2"

_GIGACHAT_TOKEN_CACHE: dict[str, tuple[str, float]] = {}


@dataclass(frozen=True)
class LLMCompletionResult:
    provider: str
    model: str
    key_label: str
    raw_text: str

    @property
    def model_label(self) -> str:
        return f"{self.provider}:{self.model}"


@dataclass(frozen=True)
class _LLMAttempt:
    provider: str
    model: str
    api_key: str
    key_label: str

    @property
    def label(self) -> str:
        return f"{self.provider}:{self.model}/{self.key_label}"


class LLMFailoverError(RuntimeError):
    def __init__(self, errors: list[str]):
        self.errors = errors
        super().__init__("All LLM providers failed: " + " | ".join(errors))


def _split_env_list(value: str | None) -> list[str]:
    if not value:
        return []
    return [item.strip() for item in re.split(r"[,;\n]+", value) if item.strip()]


def _dedupe(items: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        if item and item not in seen:
            out.append(item)
            seen.add(item)
    return out


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _timeout_seconds() -> float:
    return float(os.getenv("LLM_TIMEOUT_SECONDS", "60"))


def _safe_error(exc: Exception) -> str:
    text = str(exc).replace("\n", " ").strip()
    return text[:500] if text else exc.__class__.__name__


def _log(message: str) -> None:
    if _env_bool("LLM_FAILOVER_LOG_ENABLED", True):
        print(f"[llm-failover] {message}", flush=True)


def _collect_gemini_keys() -> list[str]:
    keys = []
    keys.extend(_split_env_list(os.getenv("GEMINI_API_KEYS")))
    keys.extend(
        [
            os.getenv("GEMINI_API_KEY", "").strip(),
            os.getenv("GEMINI_API_KEY_FALLBACK", "").strip(),
        ]
    )
    for index in range(2, 11):
        keys.append(os.getenv(f"GEMINI_API_KEY_{index}", "").strip())
    return _dedupe(keys)


def _collect_gigachat_keys() -> list[str]:
    keys = []
    keys.extend(_split_env_list(os.getenv("GIGACHAT_API_KEYS")))
    keys.extend(
        [
            os.getenv("GIGACHAT_API_KEY", "").strip(),
            os.getenv("GIGACHAT_API_KEY_FALLBACK", "").strip(),
        ]
    )
    for index in range(2, 11):
        keys.append(os.getenv(f"GIGACHAT_API_KEY_{index}", "").strip())
    return _dedupe(keys)


def _gemini_models(primary_model: str) -> list[str]:
    configured_models = _split_env_list(os.getenv("GEMINI_MODELS"))
    if configured_models:
        return _dedupe(configured_models)

    fallback_models = _split_env_list(os.getenv("GEMINI_FALLBACK_MODELS"))
    if fallback_models:
        return _dedupe([primary_model, *fallback_models])

    defaults = list(DEFAULT_GEMINI_MODELS)
    return _dedupe([primary_model, *defaults])


def _build_attempts(primary_model: str) -> list[_LLMAttempt]:
    load_dotenv()
    attempts: list[_LLMAttempt] = []

    for model in _gemini_models(primary_model):
        for index, api_key in enumerate(_collect_gemini_keys(), start=1):
            attempts.append(
                _LLMAttempt(
                    provider="gemini",
                    model=model,
                    api_key=api_key,
                    key_label=f"key#{index}",
                )
            )

    gigachat_model = os.getenv("GIGACHAT_MODEL", DEFAULT_GIGACHAT_MODEL).strip() or DEFAULT_GIGACHAT_MODEL
    for index, api_key in enumerate(_collect_gigachat_keys(), start=1):
        attempts.append(
            _LLMAttempt(
                provider="gigachat",
                model=gigachat_model,
                api_key=api_key,
                key_label=f"key#{index}",
            )
        )

    return attempts


@lru_cache(maxsize=16)
def _make_openai_client(api_key: str, base_url: str, timeout_seconds: float) -> OpenAI:
    return OpenAI(api_key=api_key, base_url=base_url, timeout=timeout_seconds, max_retries=0)


def make_gemini_client(api_key: str | None = None, base_url: str | None = None) -> OpenAI:
    load_dotenv()
    selected_key = api_key or os.environ["GEMINI_API_KEY"]
    selected_base_url = base_url or os.environ.get("GEMINI_URL", DEFAULT_GEMINI_URL)
    return _make_openai_client(selected_key, selected_base_url, _timeout_seconds())


def _call_gemini(attempt: _LLMAttempt, messages: list[dict[str, str]], temperature: float) -> str:
    client = make_gemini_client(api_key=attempt.api_key)
    resp = client.chat.completions.create(
        model=attempt.model,
        messages=messages,
        temperature=temperature,
    )
    return resp.choices[0].message.content or ""


def _normalize_basic_auth(api_key: str) -> str:
    if api_key.lower().startswith(("basic ", "bearer ")):
        return api_key
    return f"Basic {api_key}"


def _gigachat_verify_ssl() -> bool:
    return _env_bool("GIGACHAT_VERIFY_SSL", False)


def _gigachat_access_token(api_key: str) -> str:
    now = time.time()
    cached = _GIGACHAT_TOKEN_CACHE.get(api_key)
    if cached and cached[1] > now + 60:
        return cached[0]

    auth_url = os.getenv("GIGACHAT_AUTH_URL", DEFAULT_GIGACHAT_AUTH_URL)
    scope = os.getenv("GIGACHAT_SCOPE", DEFAULT_GIGACHAT_SCOPE)
    headers = {
        "Authorization": _normalize_basic_auth(api_key),
        "RqUID": str(uuid.uuid4()),
        "Content-Type": "application/x-www-form-urlencoded",
        "Accept": "application/json",
    }
    with httpx.Client(verify=_gigachat_verify_ssl(), timeout=_timeout_seconds()) as client:
        response = client.post(auth_url, headers=headers, data={"scope": scope})
        response.raise_for_status()
        payload = response.json()

    token = str(payload.get("access_token") or "")
    if not token:
        raise RuntimeError("GigaChat OAuth response does not contain access_token")

    expires_at = payload.get("expires_at")
    try:
        expires_at_float = float(expires_at)
        if expires_at_float > 10_000_000_000:
            expires_at_float /= 1000
    except (TypeError, ValueError):
        expires_at_float = now + 25 * 60

    _GIGACHAT_TOKEN_CACHE[api_key] = (token, expires_at_float)
    return token


def _call_gigachat(attempt: _LLMAttempt, messages: list[dict[str, str]], temperature: float) -> str:
    token = _gigachat_access_token(attempt.api_key)
    base_url = os.getenv("GIGACHAT_BASE_URL", DEFAULT_GIGACHAT_BASE_URL).rstrip("/")
    payload: dict[str, Any] = {
        "model": attempt.model,
        "messages": messages,
        "temperature": temperature,
    }
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/json",
        "Content-Type": "application/json",
    }
    with httpx.Client(verify=_gigachat_verify_ssl(), timeout=_timeout_seconds()) as client:
        response = client.post(f"{base_url}/chat/completions", headers=headers, json=payload)
        response.raise_for_status()
        data = response.json()

    return str(data["choices"][0]["message"].get("content") or "")


def _ensure_json_response(raw_text: str) -> None:
    match = re.search(r"\{.*\}", raw_text or "", flags=re.DOTALL)
    if not match:
        raise RuntimeError("LLM response does not contain JSON")
    json.loads(match.group(0))


def complete_chat_with_failover(
    *,
    primary_model: str,
    messages: list[dict[str, str]],
    temperature: float,
    require_json: bool = False,
) -> LLMCompletionResult:
    attempts = _build_attempts(primary_model)
    if not attempts:
        raise LLMFailoverError(["no configured Gemini or GigaChat keys"])

    errors: list[str] = []
    for index, attempt in enumerate(attempts, start=1):
        if index == 1:
            _log(f"trying {attempt.provider} model={attempt.model} {attempt.key_label}")
        else:
            _log(f"switching to {attempt.provider} model={attempt.model} {attempt.key_label}")

        try:
            if attempt.provider == "gemini":
                raw_text = _call_gemini(attempt, messages, temperature)
            elif attempt.provider == "gigachat":
                raw_text = _call_gigachat(attempt, messages, temperature)
            else:
                raise RuntimeError(f"Unknown LLM provider: {attempt.provider}")
            if require_json:
                _ensure_json_response(raw_text)
        except Exception as exc:
            safe_error = _safe_error(exc)
            errors.append(f"{attempt.label}: {safe_error}")
            _log(f"failed {attempt.provider} model={attempt.model} {attempt.key_label}: {safe_error}")
            continue

        _log(f"success {attempt.provider} model={attempt.model} {attempt.key_label}")
        return LLMCompletionResult(
            provider=attempt.provider,
            model=attempt.model,
            key_label=attempt.key_label,
            raw_text=raw_text,
        )

    raise LLMFailoverError(errors)
