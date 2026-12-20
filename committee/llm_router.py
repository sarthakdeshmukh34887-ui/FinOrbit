"""Gemini-only LLM router with two credential profiles, circuit breakers, and bounded retries.

Agent-to-profile routing (never crossed on failure):
- Gain        -> Gemini · Strategy  (GEMINI_STRATEGY_API_KEY / GEMINI_STRATEGY_MODEL)
- Habits      -> Gemini · Review    (GEMINI_REVIEW_API_KEY / GEMINI_REVIEW_MODEL)
- Risk        -> Gemini · Review    (GEMINI_REVIEW_API_KEY / GEMINI_REVIEW_MODEL)
- Boss        -> Gemini · Strategy  (GEMINI_STRATEGY_API_KEY / GEMINI_STRATEGY_MODEL)

A Strategy failure never falls back to the Review key, and vice versa.
Each profile has an independent rate limiter and circuit breaker.
"""

from __future__ import annotations

import threading
import time
from typing import Any, Callable, Literal, Optional, Protocol, Type, TypeVar

from langchain_google_genai import ChatGoogleGenerativeAI
from pydantic import BaseModel

from committee.config import AppSettings, sanitize_secrets
from committee.schemas import AgentProvenance, AgentStatus, ProviderName

TModel = TypeVar("TModel", bound=BaseModel)
AgentName = Literal["Gain", "Habits", "Risk", "Boss"]
CredentialProfile = Literal["Strategy", "Review"]

AGENT_PROFILE_MAP: dict[AgentName, dict[str, Any]] = {
    "Gain": {
        "profile": "Strategy",
        "model_setting": "gemini_strategy_model",
        "role_title": "The Hunter",
    },
    "Habits": {
        "profile": "Review",
        "model_setting": "gemini_review_model",
        "role_title": "The Historian",
    },
    "Risk": {
        "profile": "Review",
        "model_setting": "gemini_review_model",
        "role_title": "The Guardian",
    },
    "Boss": {
        "profile": "Strategy",
        "model_setting": "gemini_strategy_model",
        "role_title": "The Arbiter",
    },
}

# Legacy alias for compatibility
AGENT_PROVIDER_MAP = AGENT_PROFILE_MAP

_PERMANENT_ERROR_MARKERS = (
    "no credits remaining",
    "insufficient_quota",
    "invalid_api_key",
    "authentication",
    "permission",
    "api_key",
    "quota",
)


class ProfileRateLimiter:
    """Thread-safe per-profile minimum-interval rate limiter."""

    def __init__(self, rpm: int = 30) -> None:
        self._min_interval = 60.0 / max(1, rpm)
        self._lock = threading.Lock()
        self._last_call = 0.0

    def acquire(self) -> None:
        with self._lock:
            now = time.monotonic()
            wait = self._min_interval - (now - self._last_call)
            if wait > 0:
                time.sleep(wait)
            self._last_call = time.monotonic()


class ProfileCircuitBreaker:
    """Per-profile circuit breaker. Opens on permanent failures or repeated
    transient failures, blocking further calls through that profile until reset."""

    def __init__(
        self,
        profile: str,
        failure_threshold: int = 3,
        reset_timeout_seconds: float = 300.0,
    ) -> None:
        self._profile = profile
        self._failure_threshold = failure_threshold
        self._reset_timeout_seconds = reset_timeout_seconds
        self._lock = threading.Lock()
        self._consecutive_failures = 0
        self._opened_at: Optional[float] = None

    def record_success(self) -> None:
        with self._lock:
            self._consecutive_failures = 0
            self._opened_at = None

    def record_failure(self, is_permanent: bool) -> None:
        with self._lock:
            if is_permanent:
                self._opened_at = time.monotonic()
                self._consecutive_failures = self._failure_threshold
            else:
                self._consecutive_failures += 1
                if (
                    self._consecutive_failures >= self._failure_threshold
                    and self._opened_at is None
                ):
                    self._opened_at = time.monotonic()

    def is_open(self) -> bool:
        with self._lock:
            if self._opened_at is None:
                return False
            if time.monotonic() - self._opened_at >= self._reset_timeout_seconds:
                self._consecutive_failures = 0
                self._opened_at = None
                return False
            return True

    def reset(self) -> None:
        with self._lock:
            self._consecutive_failures = 0
            self._opened_at = None


class StructuredLLMClient(Protocol):
    """Protocol for provider-neutral structured LLM invocation (real or mocked)."""

    def invoke_structured(
        self,
        provider: ProviderName,
        model: str,
        system_prompt: str,
        user_prompt: str,
        schema: Type[TModel],
        temperature: float,
        timeout_seconds: int,
        credential_profile: CredentialProfile,
    ) -> TModel:
        ...


class LangChainGeminiClient:
    """Real Google Gemini client using langchain-google-genai structured output."""

    def __init__(
        self,
        api_key: str,
        model: str,
        temperature: float,
        timeout_seconds: int,
        max_output_tokens: int,
    ) -> None:
        self._api_key = api_key
        self._model = model
        self._temperature = temperature
        self._timeout_seconds = timeout_seconds
        self._max_output_tokens = max_output_tokens

    def invoke_structured(
        self,
        provider: ProviderName,
        model: str,
        system_prompt: str,
        user_prompt: str,
        schema: Type[TModel],
        temperature: float,
        timeout_seconds: int,
        credential_profile: CredentialProfile,
    ) -> TModel:
        from langchain_core.messages import HumanMessage, SystemMessage

        if provider != ProviderName.GEMINI:
            raise ValueError(f"Unsupported provider: {provider}")

        llm = ChatGoogleGenerativeAI(
            model=model or self._model,
            google_api_key=self._api_key,
            temperature=temperature if temperature is not None else self._temperature,
            timeout=timeout_seconds or self._timeout_seconds,
            max_retries=0,
            max_output_tokens=self._max_output_tokens,
        )

        structured_llm = llm.with_structured_output(schema)
        result = structured_llm.invoke(
            [
                SystemMessage(content=system_prompt),
                HumanMessage(content=user_prompt),
            ]
        )
        if isinstance(result, schema):
            return result
        return schema.model_validate(result)


class SingleClientFactory:
    """Backward-compatible factory returning one client for every profile.

    Used when a single mock/stub client is injected. Real runs always use
    GeminiClientFactory so each profile has its own credential.
    """

    def __init__(self, client: StructuredLLMClient) -> None:
        self._client = client

    def get_client(self, profile: CredentialProfile) -> StructuredLLMClient:
        return self._client


class GeminiClientFactory:
    """Creates and caches Gemini clients per credential profile.

    Each client is bound to a specific API key and model at construction time.
    Clients for the same profile are reused safely across concurrent calls.
    """

    def __init__(self, settings: AppSettings) -> None:
        self._settings = settings
        self._lock = threading.Lock()
        self._clients: dict[CredentialProfile, LangChainGeminiClient] = {}

    def get_client(self, profile: CredentialProfile) -> LangChainGeminiClient:
        with self._lock:
            if profile not in self._clients:
                if profile == "Strategy":
                    api_key = self._settings.gemini_strategy_api_key.get_secret_value()
                    model = self._settings.gemini_strategy_model
                elif profile == "Review":
                    api_key = self._settings.gemini_review_api_key.get_secret_value()
                    model = self._settings.gemini_review_model
                else:
                    raise ValueError(f"Unknown credential profile: {profile}")
                self._clients[profile] = LangChainGeminiClient(
                    api_key=api_key,
                    model=model,
                    temperature=self._settings.gemini_temperature,
                    timeout_seconds=self._settings.gemini_timeout_seconds,
                    max_output_tokens=self._settings.gemini_max_output_tokens,
                )
            return self._clients[profile]


class LLMRouter:
    """Routes each agent strictly to its assigned Gemini credential profile.

    Gain and Boss use the Strategy profile; Habits and Risk use the Review
    profile. Failures never cross profiles. Each profile has an independent
    rate limiter and circuit breaker.
    """

    def __init__(
        self,
        settings: AppSettings,
        client: Optional[StructuredLLMClient] = None,
        client_factory: Optional[Any] = None,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> None:
        self.settings = settings
        if client_factory is not None:
            self._factory = client_factory
        elif client is not None:
            self._factory = SingleClientFactory(client)
        else:
            self._factory = GeminiClientFactory(settings)
        self._sleep = sleep_fn
        self._limiters: dict[CredentialProfile, ProfileRateLimiter] = {
            "Strategy": ProfileRateLimiter(settings.gemini_strategy_rpm),
            "Review": ProfileRateLimiter(settings.gemini_review_rpm),
        }
        self._circuit_breakers: dict[CredentialProfile, ProfileCircuitBreaker] = {
            "Strategy": ProfileCircuitBreaker("Strategy"),
            "Review": ProfileCircuitBreaker("Review"),
        }
        self._validate_settings()

    def _validate_settings(self) -> None:
        """Validate both Gemini profiles at startup. Never prints key values."""
        strategy_key = self.settings.gemini_strategy_api_key.get_secret_value().strip()
        review_key = self.settings.gemini_review_api_key.get_secret_value().strip()
        if not strategy_key or strategy_key in {"replace-me"} or strategy_key.startswith("your-"):
            raise ValueError("GEMINI_STRATEGY_API_KEY is missing or a placeholder value.")
        if not review_key or review_key in {"replace-me"} or review_key.startswith("your-"):
            raise ValueError("GEMINI_REVIEW_API_KEY is missing or a placeholder value.")
        if not self.settings.gemini_strategy_model.strip():
            raise ValueError("GEMINI_STRATEGY_MODEL must be configured.")
        if not self.settings.gemini_review_model.strip():
            raise ValueError("GEMINI_REVIEW_MODEL must be configured.")

    def model_for_agent(
        self, agent_name: AgentName
    ) -> tuple[CredentialProfile, str, str]:
        """Return (credential_profile, model, role_title) for an agent."""
        entry = AGENT_PROFILE_MAP[agent_name]
        profile = entry["profile"]
        model = getattr(self.settings, entry["model_setting"])
        role_title = entry["role_title"]
        return profile, model, role_title

    def _is_permanent_error(self, error_text: str) -> bool:
        lower = error_text.lower()
        return any(marker in lower for marker in _PERMANENT_ERROR_MARKERS)

    def invoke_agent(
        self,
        agent_name: AgentName,
        system_prompt: str,
        user_prompt: str,
        schema: Type[TModel],
        transcript_builder: Callable[[TModel], str],
    ) -> tuple[Optional[TModel], AgentProvenance]:
        profile, model, role_title = self.model_for_agent(agent_name)
        max_attempts = 1 + self.settings.gemini_max_retries
        start_time = time.perf_counter()
        attempts_made = 0
        last_error: Optional[str] = None

        # Circuit breaker: if the profile is open, fail immediately without
        # calling the model. This prevents repeating a known failure across
        # every remaining symbol in the universe.
        if self._circuit_breakers[profile].is_open():
            last_error = f"{profile} profile circuit breaker is open; agent call skipped."
            latency_ms = round((time.perf_counter() - start_time) * 1000.0, 2)
            return None, AgentProvenance(
                agent_name=agent_name,
                role_title=role_title,
                provider=ProviderName.GEMINI,
                credential_profile=profile,
                model=model,
                status=AgentStatus.FAILED,
                attempt_count=0,
                latency_ms=latency_ms,
                error=last_error,
            )

        for attempt in range(1, max_attempts + 1):
            attempts_made = attempt
            try:
                self._limiters[profile].acquire()
                client = self._factory.get_client(profile)
                raw_result = client.invoke_structured(
                    provider=ProviderName.GEMINI,
                    model=model,
                    system_prompt=system_prompt,
                    user_prompt=user_prompt,
                    schema=schema,
                    temperature=self.settings.gemini_temperature,
                    timeout_seconds=self.settings.gemini_timeout_seconds,
                    credential_profile=profile,
                )
                validated = (
                    raw_result if isinstance(raw_result, schema) else schema.model_validate(raw_result)
                )
                self._circuit_breakers[profile].record_success()
                latency_ms = round((time.perf_counter() - start_time) * 1000.0, 2)
                return validated, AgentProvenance(
                    agent_name=agent_name,
                    role_title=role_title,
                    provider=ProviderName.GEMINI,
                    credential_profile=profile,
                    model=model,
                    status=AgentStatus.SUCCESS,
                    attempt_count=attempts_made,
                    latency_ms=latency_ms,
                    transcript=transcript_builder(validated),
                )
            except Exception as exc:
                last_error = sanitize_secrets(str(exc), self.settings)
                lower_err = last_error.lower()
                is_permanent = self._is_permanent_error(lower_err)
                if is_permanent:
                    self._circuit_breakers[profile].record_failure(is_permanent=True)
                    break
                if attempt < max_attempts:
                    # Longer backoff for 429, 500, and 503 errors to respect Gemini rate limits and demand
                    if "429" in lower_err or "500" in lower_err or "503" in lower_err or "resource_exhausted" in lower_err or "unavailable" in lower_err:
                        delay = min(20.0 * attempt, 90.0)
                    else:
                        delay = min(5.0 * attempt, 15.0)
                    self._sleep(delay)

        self._circuit_breakers[profile].record_failure(is_permanent=False)
        latency_ms = round((time.perf_counter() - start_time) * 1000.0, 2)
        return None, AgentProvenance(
            agent_name=agent_name,
            role_title=role_title,
            provider=ProviderName.GEMINI,
            credential_profile=profile,
            model=model,
            status=AgentStatus.FAILED,
            attempt_count=attempts_made,
            latency_ms=latency_ms,
            error=last_error or "Unknown provider error",
        )
