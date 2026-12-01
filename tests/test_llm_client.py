import pytest

import core.llm_client as llm_module
from core.llm_client import LLMClient


class FakeMessage:
    def __init__(self, content):
        self.content = content
        self.reasoning = None


class FakeChoice:
    def __init__(self, content):
        self.message = FakeMessage(content)
        self.finish_reason = "stop"


class FakeUsage:
    prompt_tokens = 100
    completion_tokens = 50


class FakeResponse:
    def __init__(self, content):
        self.choices = [FakeChoice(content)]
        self.usage = FakeUsage()
        self.id = "test-response"


class FakeChat:
    def __init__(self):
        self.completions = self

    def create(self, **kwargs):
        return FakeResponse("Mock OpenRouter response")


class FakeOpenAIClient:
    def __init__(self, **kwargs):
        self.chat = FakeChat()


def create_client(monkeypatch):
    monkeypatch.setattr(
        llm_module,
        "OPENROUTER_API_KEY",
        "test-api-key",
    )
    monkeypatch.setattr(
        llm_module,
        "OpenAI",
        FakeOpenAIClient,
    )
    return LLMClient()


def test_llm_client_initialization(monkeypatch):
    client = create_client(monkeypatch)

    assert client.model == llm_module.OPENROUTER_MODEL
    assert client.client is not None


def test_llm_client_rejects_missing_api_key(monkeypatch):
    monkeypatch.setattr(
        llm_module,
        "OPENROUTER_API_KEY",
        "",
    )

    with pytest.raises(ValueError, match="OPENROUTER_API_KEY"):
        LLMClient()


def test_llm_client_generates_response(monkeypatch):
    client = create_client(monkeypatch)

    result = client.generate_response(
        system_prompt="You are a test agent.",
        user_prompt="Test CodePilot.",
    )

    assert result == "Mock OpenRouter response"


def test_llm_client_wraps_api_errors(monkeypatch):
    client = create_client(monkeypatch)

    class FailingCompletions:
        def create(self, **kwargs):
            raise RuntimeError("Simulated API failure")

    client.client.chat.completions = FailingCompletions()

    with pytest.raises(RuntimeError, match="Simulated API failure"):
        client.generate_response(
            system_prompt="Test system prompt",
            user_prompt="Test user prompt",
        )


def test_llm_client_retries_temporary_rate_limit(monkeypatch):
    client = create_client(monkeypatch)

    class FakeRateLimitError(Exception):
        pass

    monkeypatch.setattr(
        llm_module,
        "RateLimitError",
        FakeRateLimitError,
    )
    monkeypatch.setattr(
        llm_module.time,
        "sleep",
        lambda delay: None,
    )
    monkeypatch.setattr(
        llm_module.random,
        "uniform",
        lambda start, end: 0,
    )

    class RetryCompletions:
        def __init__(self):
            self.calls = 0

        def create(self, **kwargs):
            self.calls += 1

            if self.calls == 1:
                raise FakeRateLimitError("Temporary rate limit")

            return FakeResponse("Successful retry")

    fake = RetryCompletions()
    client.client.chat.completions = fake

    result = client.generate_response(
        system_prompt="Test system prompt",
        user_prompt="Test user prompt",
    )

    assert result == "Successful retry"
    assert fake.calls == 2


def test_llm_client_retries_groq_tpm_window_with_parsed_delay(monkeypatch):
    client = create_client(monkeypatch)
    recorded_delays = []

    class FakeRateLimitError(Exception):
        pass

    monkeypatch.setattr(
        llm_module,
        "RateLimitError",
        FakeRateLimitError,
    )
    monkeypatch.setattr(
        llm_module.time,
        "sleep",
        lambda delay: recorded_delays.append(delay),
    )

    class GroqTpmCompletions:
        def __init__(self):
            self.calls = 0

        def create(self, **kwargs):
            self.calls += 1

            if self.calls == 1:
                raise FakeRateLimitError(
                    "Error code: 429 - Rate limit reached for model "
                    "openai/gpt-oss-20b in organization org_test "
                    "service tier on_demand on tokens per minute (TPM): "
                    "Limit 8000, Used 7925, Requested 1387. "
                    "Please try again in 9.84s."
                )

            return FakeResponse("Recovered after TPM window reset")

    fake = GroqTpmCompletions()
    client.client.chat.completions = fake

    result = client.generate_response(
        system_prompt="Test system prompt",
        user_prompt="Test user prompt",
    )

    assert result == "Recovered after TPM window reset"
    assert fake.calls == 2
    assert len(recorded_delays) == 1
    assert recorded_delays[0] == pytest.approx(10.84, rel=1e-2)


def test_llm_client_does_not_retry_oversized_rate_limit(monkeypatch):
    client = create_client(monkeypatch)

    class FakeRateLimitError(Exception):
        pass

    monkeypatch.setattr(
        llm_module,
        "RateLimitError",
        FakeRateLimitError,
    )

    class OversizedCompletions:
        def __init__(self):
            self.calls = 0

        def create(self, **kwargs):
            self.calls += 1
            raise FakeRateLimitError(
                "Request too large for tokens per minute limit"
            )

    fake = OversizedCompletions()
    client.client.chat.completions = fake

    with pytest.raises(RuntimeError, match="rate limit exceeded"):
        client.generate_response(
            system_prompt="Test system prompt",
            user_prompt="Test user prompt",
        )

    assert fake.calls == 1


def test_llm_client_handles_http_413_without_retry(monkeypatch):
    client = create_client(monkeypatch)

    class FakeHTTPResponse:
        status_code = 413

    class FakeAPIStatusError(Exception):
        def __init__(self, message, *, response, body):
            super().__init__(message)
            self.status_code = response.status_code
            self.body = body

    monkeypatch.setattr(
        llm_module,
        "APIStatusError",
        FakeAPIStatusError,
    )

    class OversizedCompletions:
        def __init__(self):
            self.calls = 0

        def create(self, **kwargs):
            self.calls += 1
            raise FakeAPIStatusError(
                "Request too large",
                response=FakeHTTPResponse(),
                body={"error": "Request too large"},
            )

    fake = OversizedCompletions()
    client.client.chat.completions = fake

    with pytest.raises(RuntimeError, match="HTTP 413"):
        client.generate_response(
            system_prompt="Test system prompt",
            user_prompt="Test user prompt",
        )

    assert fake.calls == 1


def test_llm_client_rejects_empty_prompts(monkeypatch):
    client = create_client(monkeypatch)

    with pytest.raises(ValueError, match="System prompt"):
        client.generate_response(
            system_prompt="",
            user_prompt="Test user prompt",
        )

    with pytest.raises(ValueError, match="User prompt"):
        client.generate_response(
            system_prompt="Test system prompt",
            user_prompt="",
        )


def test_llm_client_rejects_invalid_token_limit(monkeypatch):
    client = create_client(monkeypatch)

    with pytest.raises(ValueError, match="positive integer"):
        client.generate_response(
            system_prompt="Test system prompt",
            user_prompt="Test user prompt",
            max_tokens=0,
        )