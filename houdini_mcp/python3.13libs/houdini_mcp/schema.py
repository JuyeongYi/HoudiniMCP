"""Carry the argument descriptions of the docstring into the MCP input schema.

The MCP SDK (`mcp.server.mcpserver`) builds a pydantic model from the function signature and emits the
inputSchema. It does not read the docstring's Args section, so left as is every argument's description would be empty.
So a new signature is made with the signature's annotations wrapped as `Annotated[T, Field(description=...)]`
and set on the wrapper's `__signature__`. `inspect.signature` looks at `__signature__` before
following `__wrapped__`, so the SDK reads this one.

`typing.Literal[...]` is turned into a JSON Schema `enum` by pydantic. Nothing more to do.

pydantic and the SDK are imported inside functions. Tool packs use only the registry at the pythonrc stage,
so even in an environment without the SDK, merely reading this module must not break.
"""

from __future__ import annotations

import inspect
from typing import Annotated, Any, Callable

from .registry import ToolSpec


def described_signature(spec: ToolSpec) -> inspect.Signature | None:
    """Signature with argument descriptions carried in the annotations. None if it cannot be built (the original signature is used).

    Arguments without annotations are left as is - because the SDK has to take the branch that attaches
    a string schema to such arguments (wrapping them in Any would lose the type).
    """
    try:
        signature = inspect.signature(spec.fn, eval_str=True)
    except Exception:  # noqa: BLE001 - if annotations cannot be resolved, neither can the SDK. It is the SDK's job to report.
        return None
    if not spec.arg_docs:
        return signature
    from pydantic import Field

    params = []
    for param in signature.parameters.values():
        doc = spec.arg_docs.get(param.name)
        if doc and param.annotation is not inspect.Parameter.empty:
            param = param.replace(annotation=Annotated[param.annotation, Field(description=doc)])
        params.append(param)
    return signature.replace(parameters=params)


def attach(wrapper: Callable[..., Any], spec: ToolSpec) -> Callable[..., Any]:
    """Set the signature with descriptions on the wrapper. If that fails, return the wrapper as is."""
    try:
        signature = described_signature(spec)
    except Exception:  # noqa: BLE001 - the tool must register even if descriptions cannot be carried
        signature = None
    if signature is not None:
        wrapper.__signature__ = signature  # type: ignore[attr-defined]
    return wrapper


def input_schema(spec: ToolSpec) -> dict[str, Any]:
    """The same inputSchema the server emits via tools/list.

    If the SDK is present, it is built through the same path as the server (func_metadata). If not (unit tests),
    a minimal schema holding only names, required flags and descriptions is built from the signature.
    """

    def probe(*args: Any, **kwargs: Any) -> Any:  # empty function to carry the signature
        return None

    probe.__name__ = spec.name
    attach(probe, spec)
    try:
        from mcp.server.mcpserver.utilities.func_metadata import func_metadata
    except ImportError:
        return _fallback_schema(spec)
    schema = func_metadata(probe, structured_output=False).arg_model.model_json_schema(by_alias=True)
    schema["additionalProperties"] = False  # same contract as forbid_unknown_arguments
    return schema


def forbid_unknown_arguments(tool: Any) -> None:
    """Make Tools registered with the SDK reject unknown arguments.

    The SDK's argument model silently discards unknown arguments. So with a wrong name like `disconnect_input(path, input=4)`,
    it ran with the default (input_index=0) without any error and disconnected the wrong input (2026-10-06 test
    session report H3). If the argument model is changed to an extra="forbid" subclass, pydantic rejects with "Extra inputs are not
    permitted" (observe records it as rejected), and through the schema's additionalProperties: false
    the client and model know in advance too. The SDK reads fn_metadata.arg_model on every call (func_metadata.py).

    pydantic's wording does not tell the right name. The model needs a clue to fix a wrong name
    (it got `load_package(key=...)` wrong repeatedly, H10), so the before validator rejects first with the list of correct arguments attached.
    extra="forbid" is the backstop for cases that pass that check.
    """
    from pydantic import model_validator  # called only when the server (SDK) is present. The registry-only side does not need pydantic

    meta = getattr(tool, "fn_metadata", None)
    base = getattr(meta, "arg_model", None)
    if base is None:
        return
    names = [field.alias or name for name, field in base.model_fields.items()]
    tool_name = getattr(tool, "name", base.__name__)

    def reject_unknown(cls: type, data: Any) -> Any:
        if isinstance(data, dict):
            unknown = [key for key in data if key not in names]
            if unknown:
                listed = ", ".join(repr(key) for key in unknown)
                raise ValueError(
                    f"{tool_name} has no argument {listed}. Valid arguments: {', '.join(names)}."
                )
        return data

    config = dict(base.model_config)
    config["extra"] = "forbid"
    meta.arg_model = type(base.__name__, (base,), {
        "model_config": config,
        "__module__": base.__module__,
        "_reject_unknown": model_validator(mode="before")(classmethod(reject_unknown)),
    })
    parameters = getattr(tool, "parameters", None)
    if isinstance(parameters, dict):
        parameters["additionalProperties"] = False


def _fallback_schema(spec: ToolSpec) -> dict[str, Any]:
    signature = inspect.signature(spec.fn)
    properties: dict[str, Any] = {}
    required: list[str] = []
    for param in signature.parameters.values():
        entry: dict[str, Any] = {"title": param.name}
        if param.name in spec.arg_docs:
            entry["description"] = spec.arg_docs[param.name]
        if param.default is inspect.Parameter.empty:
            required.append(param.name)
        else:
            entry["default"] = param.default if _jsonable(param.default) else repr(param.default)
        properties[param.name] = entry
    schema: dict[str, Any] = {"type": "object", "properties": properties, "additionalProperties": False}
    if required:
        schema["required"] = required
    return schema


def _jsonable(value: Any) -> bool:
    return value is None or isinstance(value, (bool, int, float, str, list, dict, tuple))
