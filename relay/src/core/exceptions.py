"""Domain exceptions with structured error codes and HTTP status mappings."""

from __future__ import annotations

from typing import Any


class RelayError(Exception):
    """Base exception for all Relay domain and engine errors."""

    status_code: int = 500
    code: str = "internal_error"

    def __init__(
        self,
        message: str,
        *,
        code: str | None = None,
        status_code: int | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        if code is not None:
            self.code = code
        if status_code is not None:
            self.status_code = status_code
        self.details = details or {}


class ValidationError(RelayError):
    status_code = 422
    code = "validation_error"


class NotFoundError(RelayError):
    status_code = 404
    code = "not_found"


class ConflictError(RelayError):
    status_code = 409
    code = "conflict"


class UnauthorizedError(RelayError):
    status_code = 401
    code = "unauthorized"


class ForbiddenError(RelayError):
    status_code = 403
    code = "forbidden"


class RateLimitError(RelayError):
    status_code = 429
    code = "rate_limit_exceeded"


class TemplateResolutionError(RelayError):
    status_code = 400
    code = "template_resolution_error"


class ApprovalRequiredError(RelayError):
    status_code = 403
    code = "approval_required"


class CapExceededError(RelayError):
    status_code = 400
    code = "cap_exceeded"


class TransientStepError(RelayError):
    """Raised when a step fails due to a transient network/5xx/timeout issue."""

    status_code = 503
    code = "transient_step_error"


class PermanentStepError(RelayError):
    """Raised when a step fails deterministically and should not be retried."""

    status_code = 400
    code = "permanent_step_error"
