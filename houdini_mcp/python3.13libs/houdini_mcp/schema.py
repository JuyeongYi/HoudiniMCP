"""docstring 의 인자 설명을 MCP 입력 스키마에 싣는다.

MCP SDK(`mcp.server.mcpserver`)는 함수 시그니처로 pydantic 모델을 만들어 inputSchema 를
낸다. docstring 의 Args 절은 읽지 않으므로 그대로 두면 모든 인자의 description 이 빈다.
그래서 시그니처의 애너테이션을 `Annotated[T, Field(description=...)]` 로 감싼 새
시그니처를 만들어 래퍼의 `__signature__` 에 건다. `inspect.signature` 는 `__wrapped__`
를 따라가기 전에 `__signature__` 를 먼저 보므로 SDK 가 이것을 읽는다.

`typing.Literal[...]` 은 pydantic 이 JSON Schema `enum` 으로 바꾼다. 따로 할 일이 없다.

pydantic 과 SDK 는 함수 안에서 import 한다. 툴 팩은 pythonrc 단계에서 레지스트리만
쓰므로, SDK 가 없는 환경에서도 이 모듈을 읽는 것만으로 깨지지 않게 한다.
"""

from __future__ import annotations

import inspect
from typing import Annotated, Any, Callable

from .registry import ToolSpec


def described_signature(spec: ToolSpec) -> inspect.Signature | None:
    """인자 설명을 애너테이션에 실은 시그니처. 만들 수 없으면 None(원래 시그니처를 쓴다).

    애너테이션이 없는 인자는 그대로 둔다 - SDK 가 그런 인자에 string 스키마를 붙이는
    분기를 타야 하기 때문이다(Any 로 감싸면 타입이 사라진다).
    """
    try:
        signature = inspect.signature(spec.fn, eval_str=True)
    except Exception:  # noqa: BLE001 - 애너테이션을 못 풀면 SDK 도 못 푼다. SDK 가 알릴 일이다.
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
    """래퍼에 설명을 실은 시그니처를 건다. 실패하면 래퍼를 그대로 돌려준다."""
    try:
        signature = described_signature(spec)
    except Exception:  # noqa: BLE001 - 설명을 못 실어도 툴은 등록돼야 한다
        signature = None
    if signature is not None:
        wrapper.__signature__ = signature  # type: ignore[attr-defined]
    return wrapper


def input_schema(spec: ToolSpec) -> dict[str, Any]:
    """서버가 tools/list 로 내보내는 것과 같은 inputSchema.

    SDK 가 있으면 서버와 같은 경로(func_metadata)로 만든다. 없으면(단위 테스트)
    시그니처에서 이름·필수 여부·설명만 담은 최소 스키마를 만든다.
    """

    def probe(*args: Any, **kwargs: Any) -> Any:  # 시그니처를 싣기 위한 빈 함수
        return None

    probe.__name__ = spec.name
    attach(probe, spec)
    try:
        from mcp.server.mcpserver.utilities.func_metadata import func_metadata
    except ImportError:
        return _fallback_schema(spec)
    return func_metadata(probe, structured_output=False).arg_model.model_json_schema(by_alias=True)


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
    schema: dict[str, Any] = {"type": "object", "properties": properties}
    if required:
        schema["required"] = required
    return schema


def _jsonable(value: Any) -> bool:
    return value is None or isinstance(value, (bool, int, float, str, list, dict, tuple))
