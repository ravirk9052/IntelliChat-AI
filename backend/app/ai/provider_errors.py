"""Provider-neutral errors shared by selectable chat backends."""


class AIProviderError(Exception):
    """Safe error returned by a configured AI chat provider."""

    def __init__(self, message: str, *, code: str = "provider_error", status_code: int = 502) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.status_code = status_code


class AIConfigurationError(AIProviderError):
    """Provider credentials or account access are not configured correctly."""


class AIRateLimitError(AIProviderError):
    """The provider rejected a request due to quota or rate limits."""


class AIModelUnavailableError(AIProviderError):
    """The configured provider model is unknown or unavailable to this account."""


class AIProviderTimeoutError(AIProviderError):
    """The provider request exceeded its deadline."""


class AIProviderUnavailableError(AIProviderError):
    """The provider is unavailable or returned an unexpected failure."""
