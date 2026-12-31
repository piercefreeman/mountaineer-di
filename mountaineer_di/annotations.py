from __future__ import annotations

import inspect
from functools import partial
from typing import Annotated, Any, Callable, get_args, get_origin, get_type_hints

from pydantic import PydanticUserError, TypeAdapter, ValidationError
from pydantic_core import PydanticUndefined

from .markers import _DependsMarker
from .optional_fastapi import (
    _is_fastapi_depends_instance,
    _is_fastapi_field_info_instance,
    _is_optional_request_annotation,
    _parameter_validation_error,
)

_MISSING = object()


def _type_hint_target(func: Callable[..., Any]) -> Any:
    target: Any = inspect.unwrap(func)

    if isinstance(target, partial):
        return _type_hint_target(target.func)

    if inspect.isclass(target):
        if target.__init__ is not object.__init__:
            return _type_hint_target(target.__init__)
        if target.__new__ is not object.__new__:
            return _type_hint_target(target.__new__)
        return target

    bound_function = getattr(target, "__func__", None)
    if bound_function is not None:
        return _type_hint_target(bound_function)

    if not inspect.isroutine(target) and hasattr(target, "__call__"):
        return _type_hint_target(target.__call__)

    return target


def _get_parameter_hints(func: Callable[..., Any]) -> dict[str, Any]:
    target = _type_hint_target(func)
    globalns = dict(getattr(target, "__globals__", {}))
    localns: dict[str, Any] = {}

    try:
        closure_vars = inspect.getclosurevars(target)
    except Exception:
        closure_vars = None

    if closure_vars is not None:
        globalns.update(closure_vars.globals)
        localns.update(closure_vars.nonlocals)

    try:
        return get_type_hints(
            target,
            globalns=globalns,
            localns=localns,
            include_extras=True,
        )
    except Exception:
        return {}


def _annotation_metadata(annotation: Any) -> tuple[Any, tuple[Any, ...]]:
    if get_origin(annotation) is Annotated:
        args = get_args(annotation)
        return args[0], tuple(args[1:])
    return annotation, ()


def _strip_annotated(annotation: Any) -> Any:
    stripped, _ = _annotation_metadata(annotation)
    return stripped


def _dependency_marker(
    parameter: inspect.Parameter,
    annotation: Any,
) -> Any | None:
    if isinstance(parameter.default, _DependsMarker) or _is_fastapi_depends_instance(
        parameter.default
    ):
        return parameter.default

    _, metadata = _annotation_metadata(annotation)
    for value in metadata:
        if isinstance(value, _DependsMarker) or _is_fastapi_depends_instance(value):
            return value
    return None


def _field_info(
    parameter: inspect.Parameter,
    annotation: Any,
) -> Any | None:
    if _is_fastapi_field_info_instance(parameter.default):
        return parameter.default

    _, metadata = _annotation_metadata(annotation)
    for value in metadata:
        if _is_fastapi_field_info_instance(value):
            return value
    return None


def _field_default(field_info: Any) -> Any:
    default = getattr(field_info, "default", PydanticUndefined)
    if default is PydanticUndefined:
        return _MISSING
    return default


def _callable_from_annotation(annotation: Any) -> Callable[..., Any] | None:
    candidate = _strip_annotated(annotation)
    return candidate if callable(candidate) else None


def _is_request_annotation(annotation: Any) -> bool:
    return _is_optional_request_annotation(annotation)


def _pick_query_value(values: list[str], annotation: Any) -> Any:
    if not values:
        return None
    plain_annotation = _strip_annotated(annotation)
    origin = get_origin(plain_annotation)
    if origin in (list, set, tuple):
        return values
    return values[-1]


def _validation_annotation(annotation: Any, field_info: Any | None) -> Any:
    """
    The annotation to validate a request value against, keeping every declared
    constraint: ``Annotated[...]`` metadata stays in place, and a field passed
    as the parameter default (``= Query(le=100)``) is folded in.
    """

    if field_info is None:
        return annotation
    _, metadata = _annotation_metadata(annotation)
    if any(value is field_info for value in metadata):
        return annotation
    return Annotated[annotation, field_info]


def _coerce_value(
    annotation: Any,
    raw_value: Any,
    *,
    location: str,
    name: str,
    field_info: Any | None = None,
) -> Any:
    """
    Validate a request value against its parameter's annotation.

    Returns the coerced value, or ``_MISSING`` when the annotation is a type
    pydantic has no schema for: with no way to check the value, it must not be
    injected at all.

    Raises:
        ParameterValidationError: If the value fails the declared type or
            constraints.
    """

    plain_annotation = _strip_annotated(annotation)
    if plain_annotation is inspect.Parameter.empty:
        return raw_value
    if _is_request_annotation(plain_annotation):
        return raw_value

    try:
        adapter = TypeAdapter(_validation_annotation(annotation, field_info))
    except Exception:
        return _MISSING

    try:
        return adapter.validate_python(raw_value)
    except PydanticUserError:
        # An annotation pydantic couldn't resolve, such as a forward reference
        # to a local class, only surfaces once the adapter is first used
        return _MISSING
    except ValidationError as exc:
        raise _parameter_validation_error(
            [
                {**error, "loc": (location, name, *error["loc"])}
                for error in exc.errors(include_url=False)
            ]
        ) from exc
