from typing import Any


class ExternalServiceError(Exception):
    """Raised when an upstream service call fails."""

    def __init__(
        self,
        service: str,
        message: str,
        *,
        status_code: int = 502,
        upstream_status_code: int | None = None,
        details: Any = None,
    ) -> None:
        self.service = service
        self.message = message
        self.status_code = status_code
        self.upstream_status_code = upstream_status_code
        self.details = details
        super().__init__(f"{service}: {message}")

