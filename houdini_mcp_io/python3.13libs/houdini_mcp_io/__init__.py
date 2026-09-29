"""Import/export pack: moves data between the scene and disk (native geometry, USD, Alembic, FBX, glTF, loading files).

    export       네이티브 지오메트리 내보내기(Geometry ROP)와 포맷 안내
    usd          USD 내보내기. /stage 의 USD ROP 으로 쓰고 pxr 로 다시 연다
    interchange  Alembic·FBX·glTF 내보내기. 각자의 ROP 으로 쓰고 포맷별로 검증한다
    load         파일을 씬으로 들이기(`import` 는 예약어라 모듈명이 load 다)

    _paths / _rop / _common  툴 없는 헬퍼. base 에서 필요한 부분을 복사했다
                              (팩은 서로 import 하지 않는다)

이 팩이 기존 구현과 갈라지는 지점은 둘이다.

1. **쓰는 것은 ROP 이다.** 이름과 코멘트를 달아 씬에 남기므로 사람이 같은 출력을
   다시 돌릴 수 있다. 포그라운드와 백그라운드는 같은 ROP, 실행 방식만 다르다.
2. **쓰고 끝내지 않는다.** 내보낸 파일을 포맷에 맞는 리더로 다시 열어
   점·프리미티브 수를 대조한다. 안 맞으면 안 맞는다고 돌려준다.
   `hou.Geometry.saveToFile()` 과 Geometry ROP 은 `.usd` / `.abc` / `.fbx` 확장자를
   받고도 내용은 ASCII `.geo` 를 쓴다(실측 확인). 다시 읽어 보지 않으면 이
   거짓말을 못 잡는다.

씬의 파일 참조 목록·수집·경로 치환·이식성 판정은 houdini_mcp_base 의 `deps` /
`portability` 가, 이미지 내용은 houdini_mcp_render 의 `image_info` 가, KineFX
캐릭터 FBX 는 houdini_mcp_rig 가 다룬다.

여기서 모듈을 import 하지 않는다. register_pack 이 TOOL_MODULES 를 읽어 하나씩
격리해서 읽으므로, 모듈 하나가 깨져도 나머지 툴은 등록된다.
"""

TOOL_MODULES = (
    "export",
    "usd",
    "interchange",
    "load",
)
