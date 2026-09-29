"""General hair/groom inspection pack: strand statistics, groom-chain wiring validation, hair-card fit.

컨텍스트를 가리지 않는 그룸 범용 툴만 둔다. 특정 논문의 파이프라인을 단계별 툴로
굳히지 않는다 — 헤어 카드 추출 파이프라인(Zheng 외, ACM TOG 44(6), 2025,
arXiv:2505.18805)은 HDA 로 굽고, 이 팩은 그 결과를 수치로 검사한다.
팩 루트의 `ocl/*.cl` 커널은 그 HDA 가 쓸 원본이다.

TOOL_MODULES 에 모듈 이름만 적는다. register_pack 이 하나씩 격리해서 읽으므로
모듈 하나가 깨져도 나머지 툴은 등록된다.
"""

TOOL_MODULES: tuple[str, ...] = ("strands", "groom", "cards")
