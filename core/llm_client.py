import logging
import random
import re
import time
from typing import Optional

from openai import (
    OpenAI,
    RateLimitError,
    APIStatusError,
    APIConnectionError,
    APITimeoutError,
)

from config.settings import (
    GROQ_API_KEY,
    GROQ_BASE_URL,
    GROQ_MODEL,
)

# Backward compatibility with the existing CodePilot test suite.
OPENROUTER_API_KEY = GROQ_API_KEY
OPENROUTER_MODEL = GROQ_MODEL
OPENROUTER_BASE_URL = GROQ_BASE_URL

logger = logging.getLogger(__name__)


class LLMClient:
    """Shared Groq AI client with diagnostics and controlled retries."""

    def __init__(self):
        if not OPENROUTER_API_KEY:
            raise ValueError(
                "OPENROUTER_API_KEY is missing. "
                "Configure GROQ_API_KEY in your project .env file."
            )

        self.client = OpenAI(
            api_key=OPENROUTER_API_KEY,
            base_url=OPENROUTER_BASE_URL,
            timeout=120.0,
            max_retries=0,
        )

        self.model = OPENROUTER_MODEL
        self.max_attempts = 4
        self.initial_backoff = 5.0
        self.max_backoff = 30.0
        self.max_retry_wait = 65.0

    @staticmethod
    def _is_permanent_rate_limit(error_text: str) -> bool:
        """Return True if retrying cannot succeed due to request/context size."""
        lowered = error_text.lower()

        if any(
            marker in lowered
            for marker in (
                "request too large",
                "context length",
                "maximum context",
            )
        ):
            return True

        # Check if single request alone exceeds the entire TPM limit
        # e.g. "Limit 8000, Used 0, Requested 9500"
        limit_match = re.search(r"limit\s+(\d+)", lowered)
        requested_match = re.search(r"requested\s+(\d+)", lowered)
        if limit_match and requested_match:
            limit_val = int(limit_match.group(1))
            requested_val = int(requested_match.group(1))
            if limit_val > 0 and requested_val > limit_val:
                return True

        return False

    def _extract_retry_delay(self, error: Exception, attempt: int) -> float:
        """Determine safe retry wait from headers, error message, or backoff."""
        # 1. Check HTTP Retry-After header if attached to the exception
        response = getattr(error, "response", None)
        headers = getattr(response, "headers", None) if response else None
        if headers:
            retry_after = headers.get("retry-after") or headers.get("Retry-After")
            if retry_after is not None:
                try:
                    parsed_header = float(retry_after)
                    if parsed_header > 0:
                        return min(parsed_header + 1.0, self.max_retry_wait)
                except ValueError:
                    pass

        # 2. Parse provider message (e.g. "Please try again in 9.84s" or "500ms")
        error_text = str(error)
        ms_match = re.search(
            r"try again in\s+(\d+(?:\.\d+)?)\s*ms",
            error_text,
            re.IGNORECASE,
        )
        if ms_match:
            seconds = float(ms_match.group(1)) / 1000.0
            return min(seconds + 1.0, self.max_retry_wait)

        sec_match = re.search(
            r"try again in\s+(\d+(?:\.\d+)?)\s*s",
            error_text,
            re.IGNORECASE,
        )
        if sec_match:
            seconds = float(sec_match.group(1))
            return min(seconds + 1.0, self.max_retry_wait)

        # 3. Fallback exponential backoff with small jitter
        return min(
            self.initial_backoff * (2 ** (attempt - 1)),
            self.max_backoff,
        ) + random.uniform(0, 1)

    def generate_response(
        self,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.2,
        max_tokens: int = 8192,
    ) -> str:
        """Generate a response with diagnostics and controlled retries."""

        if not isinstance(system_prompt, str) or not system_prompt.strip():
            raise ValueError("System prompt cannot be empty.")

        if not isinstance(user_prompt, str) or not user_prompt.strip():
            raise ValueError("User prompt cannot be empty.")

        if not isinstance(max_tokens, int) or max_tokens <= 0:
            raise ValueError("max_tokens must be a positive integer.")

        input_characters = len(system_prompt) + len(user_prompt)
        approximate_input_tokens = input_characters // 4

        logger.info(
            "LLM request | model=%s | input_chars=%d | "
            "approx_input_tokens=%d | max_completion_tokens=%d",
            self.model,
            input_characters,
            approximate_input_tokens,
            max_tokens,
        )

        for attempt in range(1, self.max_attempts + 1):
            try:
                response = self.client.chat.completions.create(
                    model=self.model,
                    messages=[
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_prompt},
                    ],
                    temperature=temperature,
                    max_completion_tokens=max_tokens,
                )

                if not response.choices:
                    raise RuntimeError(
                        f"The AI model {self.model} returned no response choices."
                    )

                choice = response.choices[0]
                content = choice.message.content
                usage = getattr(response, "usage", None)

                logger.info(
                    "LLM response | model=%s | attempt=%d | "
                    "prompt_tokens=%s | completion_tokens=%s | finish_reason=%s",
                    self.model,
                    attempt,
                    getattr(usage, "prompt_tokens", "unknown")
                    if usage else "unknown",
                    getattr(usage, "completion_tokens", "unknown")
                    if usage else "unknown",
                    getattr(choice, "finish_reason", None),
                )

                if getattr(choice, "finish_reason", None) == "length":
                    raise RuntimeError(
                        "The AI response was truncated. "
                        f"Model: {self.model}; "
                        f"requested max_tokens: {max_tokens}."
                    )

                if isinstance(content, list):
                    content = "".join(
                        item.text
                        for item in content
                        if getattr(item, "text", None)
                    )

                if not isinstance(content, str) or not content.strip():
                    raise RuntimeError(
                        f"The AI model {self.model} returned no usable text."
                    )

                return content.strip()

            except RateLimitError as error:
                error_text = str(error)
                permanent_error = self._is_permanent_rate_limit(error_text)

                if permanent_error or attempt == self.max_attempts:
                    logger.error("Groq rate limit cannot be retried: %s", error)
                    raise RuntimeError(
                        "Groq rate limit exceeded; request was not retried "
                        f"further. Model: {self.model}. Details: {error}"
                    ) from error

                delay = self._extract_retry_delay(error, attempt)

                logger.warning(
                    "LLM rate limit | attempt=%d/%d | retry_in=%.2fs | details=%s",
                    attempt,
                    self.max_attempts,
                    delay,
                    error_text,
                )
                time.sleep(delay)

            except APIStatusError as error:
                status_code = getattr(error, "status_code", None)

                if status_code == 413:
                    logger.error(
                        "Groq rejected oversized request | model=%s | "
                        "input_chars=%d | approximate_input_tokens=%d | "
                        "max_completion_tokens=%d",
                        self.model,
                        input_characters,
                        approximate_input_tokens,
                        max_tokens,
                    )
                    raise RuntimeError(
                        "Groq rejected the request with HTTP 413 "
                        "(Request Too Large). Repeating the same request "
                        "will not fix it. Reduce the input prompt or the "
                        "completion allowance. "
                        f"Input characters: {input_characters}; "
                        f"approximate input tokens: {approximate_input_tokens}; "
                        f"completion allowance: {max_tokens}."
                    ) from error

                raise RuntimeError(
                    f"Groq API returned HTTP {status_code}: {error}"
                ) from error

            except (APIConnectionError, APITimeoutError) as error:
                if attempt == self.max_attempts:
                    raise RuntimeError(
                        f"Groq connection failed after {attempt} attempts: "
                        f"{error}"
                    ) from error

                delay = min(
                    self.initial_backoff * (2 ** (attempt - 1)),
                    self.max_backoff,
                )

                logger.warning(
                    "LLM connection error | attempt=%d/%d | retry_in=%.1fs",
                    attempt,
                    self.max_attempts,
                    delay,
                )
                time.sleep(delay)

            except Exception as error:
                if isinstance(error, RuntimeError):
                    raise

                raise RuntimeError(
                    f"Groq LLM request failed: "
                    f"{type(error).__name__}: {error}"
                ) from error

        raise RuntimeError("LLM request failed after all retry attempts.")