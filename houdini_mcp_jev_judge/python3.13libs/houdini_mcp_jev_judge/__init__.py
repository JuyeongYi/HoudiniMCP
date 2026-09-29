"""Judgment pack: asks TypeSafe (System One) what numbers alone cannot decide.

우리 툴은 사실을 수치로 돌려준다. 점 수, NaN 개수, 프레임별 이동 거리 같은
것들이다. 그런데 **그 수치가 문제인지 의도인지**는 수치만으로 갈리지 않는다.
밤 장면은 원래 어둡고, 폭발 프레임은 원래 밝기가 튄다. 지금까지 그 해석은
고정 문턱값이 하거나(오탐) 모델이 문장으로 했다(기록에 안 남는다).

이 팩은 그 해석만 맡는다. 이미 뽑아 둔 수치와 사용자가 말한 의도를 state 로
보내고, 타입이 정해진 답(Noul/Choice/Score)과 확률·신뢰도를 받는다.

    ask        TypeSafe 호출 게이트와 공통 헬퍼 (툴 없음)
    query      ask_noul, ask_choice, ask_score - 답 타입 하나에 툴 하나
    lookup     suggest_node_type - 후보 중에서 고르기

쓰임마다 툴을 두지 않는다. 쓰임별 툴이 하던 일은 질문 문구를 짜는 것뿐이었고,
그것은 맥락을 아는 부르는 쪽이 더 잘한다. 대신 답의 타입이 세 가지뿐이므로
타입마다 툴을 하나씩 두고, 실측에서 배운 질문 작성 규칙을 `query` 모듈과 각
툴의 docstring 에 적어 둔다.

`suggest_node_type` 만 따로 남긴다. 그것은 `hou` 에서 이 설치본의 실제 노드 타입
목록을 읽어 후보로 주는, 범용 툴이 못 하는 일을 한다.

쓰려면 둘이 필요하다. `ENABLE_TYPESAFE_API=1` 과 `TYPESAFE_API_KEY`. 없으면
툴은 아무것도 보내지 않고 설정 방법을 알려 준다. 외부 API 를 쓰는 팩은 이것
하나뿐이라, 네트워크를 쓰지 않으려면 이 팩만 빼면 된다.

판정에 쓰는 사실은 **우리가 이미 측정한 값**이어야 한다. 모델에게 사실을
만들게 하지 않는다. 질문과 state 는 영어로 쓴다(Jev 의 주 훈련 언어).

여기서 모듈을 import 하지 않는다. register_pack 이 TOOL_MODULES 를 읽어 하나씩
격리해서 읽으므로, 모듈 하나가 깨져도 나머지 툴은 등록된다.
"""

TOOL_MODULES = (
    "query",
    "lookup",
)
