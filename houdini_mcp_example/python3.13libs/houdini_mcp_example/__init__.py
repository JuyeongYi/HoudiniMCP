"""Minimal example pack showing how to write a tool pack. Not loaded by default.

패키지 JSON 이 `packages/houdini_mcp_example.json.example` 로 확장자를 비켜 있어
Houdini 가 읽지 않는다. 새 팩을 만들 때 이 팩을 복사하고 JSON 이름의 `.example` 을
떼면 된다. 시험 삼아 켜 보려면 JSON 을 `.json` 으로 복사한다.

TOOL_MODULES 에 툴이 든 모듈 이름을 적으면 register_pack 이 하나씩 읽는다.
모듈을 여기서 import 하지 않는 이유는, 하나가 깨져도 나머지가 등록되게 하기
위해서다.
"""

TOOL_MODULES = ("tools",)
