from __future__ import annotations

from typing import Any, Sequence


class ParameterValidationError(ValueError):
    """
    Raised when a value taken from the request fails the type or constraints
    declared by the parameter it was about to be injected into.

    Request data is caller-controlled, so the resolver refuses to hand a value
    to a callable unless it validates. When FastAPI is installed the raised
    exception is also a ``fastapi.exceptions.RequestValidationError``, so an
    error that escapes an endpoint becomes the same 422 response FastAPI gives
    for its own parameter failures.

    Parameters:
        errors: Pydantic-style error dictionaries. Each ``loc`` starts with the
            request location (``"path"``, ``"query"``, ``"header"``,
            ``"cookie"`` or ``"body"``) followed by the parameter name.
    """

    def __init__(self, errors: Sequence[Any]) -> None:
        self._parameter_errors = list(errors)
        ValueError.__init__(self, self._parameter_errors)

    def errors(self) -> Sequence[Any]:
        return self._parameter_errors
