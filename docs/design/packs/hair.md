# houdini_mcp_hair — 스트랜드 헤어를 헤어 카드로

> 먼저 [README.md](README.md) 의 다섯 원칙을 읽는다. 이 팩은 **제3원칙(대량
> 데이터는 벌크 경로로)** 을 끝까지 밀어붙인 경우다 — 파이썬은 네트워크를 짜고
> 결과를 요약하는 접착제만 하고, **계산은 전부 OpenCL·VEX·Houdini 노드**가 한다.

**상태**: 설계 확정, 구현 시작 (2026-09-22). 실측 환경: Houdini 22.0.368,
RTX 3090, OpenCL SOP 사용 가능. Houdini 파이썬에는 `numpy` 만 있고 `torch`·
`scipy`·`nvdiffrast` 는 없다 — 그리고 있더라도 쓰지 않는다(아래).

## 무엇을 담나

논문 *Auto Hair Card Extraction for Smooth Hair with Differentiable Rendering*
(Zheng 외, ACM TOG 44(6), 2025, arXiv:2505.18805) 의 파이프라인을 Houdini
안에서 재현한다. 입력은 스트랜드 헤어(폴리라인 ns=32 샘플) + 두상 메시, 출력은
카드 nc 개(쿼드 스트립 nq=31)와 텍스처 nt 개(예: 32).

논문의 단계:

| 절 | 단계 | 핵심 |
|---|---|---|
| 4.1 | 스트랜드 클러스터링 | 샘플별 거리 γ 로 k-means → 클러스터당 카드 1장, 평균 스트랜드 |
| 4.2 | 카드 지오메트리 초기화 | 평균 스트랜드에 Bishop 프레임, 바이노멀 방향 최대 폭 W 로 쿼드 스트립. 루트 노멀은 원 위 20후보 중 투영 오차 최소 |
| 4.3 | 명시적 카드 텍스처 | 스트랜드 샘플을 카드 위 최근접점으로 투영해 (u,v)+z 오프셋 2D 곡선으로 저장. 이미지가 아니라 곡선이 텍스처 |
| 4.4 | 텍스처 축약 | 카드 텍스처를 LPIPS 거리로 k-means → nt 개만 남겨 공유 |
| 4.5 | 조인트 최적화 | 미분 렌더러(nvdiffrast)로 tangent·depth·dice 손실 + match·collision 정규화, 카드 정점·uv·tangent·폭을 함께 경사하강 |
| 4.6 | 확장 | 크로스 카드(90° 쌍), 헤어 캡(뿌리 부근 두피 텍스처) |
| 5 | 베이크 | uv 공간 스트랜드를 tangent/depth/alpha/AO 맵으로 래스터라이즈 |

비교 기준은 Houdini 내장 **Hair Card Generate**(`haircardgen` SOP, Hair Utils
셸프) + **Hair Card Texture**(`haircardtex` ROP) 다. 논문은 UE 자동 툴과 비교했고,
우리는 Houdini 에 있는 것과 비교한다. 같은 카드 수로 나란히 놓는다.

## 계산은 어디서 하나 — 파이썬이 아니다

Houdini 안에서 파이썬으로 40K 스트랜드 × 32 샘플을 도는 것은 느리다(사용자
지침). 논문이 PyTorch + nvdiffrast 를 쓰는 부분을 포함해 **모든 수치 계산을
OpenCL SOP(GPU) 와 VEX 로** 옮긴다. 툴이 만드는 것은 노드 네트워크이고, 그
네트워크는 MCP 없이도 그대로 쿡된다.

| 논문의 계산 | 우리 자리 | 이유 |
|---|---|---|
| k-means (스트랜드, 텍스처) | **먼저 내장 `cluster` SOP** (컨트롤 어트리뷰트 여러 개 + 가중치, C++). 스트랜드는 32 샘플 중 8개를 vec3 어트리뷰트 8개로 넘겨 24차원 근사. 부족하면 OpenCL 두 커널(할당·갱신)을 For-Each 피드백 + Compiled Block 안에서 | 노드가 있으면 노드를 쓴다(제1원칙의 역: 있는 전문 도구를 놓치지 않는다). OpenCL 판은 40K×200×32 가 반복당 수 ms |
| Bishop 프레임·폭·루트 노멀 20후보 | OpenCL SOP, 작업 항목 = (클러스터 × 후보) | 후보마다 소속 스트랜드 전부의 쿼드 스트립 최근접 거리를 누적. 4000 작업 항목 |
| 스트랜드 → 카드 uv 투영 | OpenCL SOP, 작업 항목 = 스트랜드 샘플 | 자기 카드의 쿼드 31개만 검사하면 되므로 BVH 불필요 |
| 텍스처 축약 거리(LPIPS) | uv 점유 격자(16×64) 디스크립터의 L2 → 같은 k-means 커널 | LPIPS 는 신경망이라 여기 없다. 점유 격자는 "비슷한 가닥 수·모양"을 충분히 가른다. 실측으로 확인할 것 |
| 조인트 최적화 (이미지 손실) | **지오메트리 공간 최소제곱**, OpenCL Solver 루프 | 아래 절 |
| 텍스처 베이크 | uv 공간 튜브를 Karma/COP 로 렌더 | 렌더러가 이미 있다 |
| 평가 지표 (PSNR·coverage·chamfer) | 12뷰 렌더 → COP 비교, chamfer 는 OpenCL `pointbvh` | 최적화가 아니라 평가에만 렌더를 쓴다 |

### 미분 렌더링을 지오메트리 최소제곱으로 바꾼다

논문 식 (3) 은 스트랜드 샘플을 카드 정점의 선형 결합으로 복원한다:

    s = u·p0 + v·p1 + (1−u−v)·p2 + z·n★

uv 와 z 를 고정하면 s 는 카드 정점 p 에 대해 **선형**이다. 논문은 이 복원을
렌더해 이미지 손실로 p 를 움직이지만, 우리는 복원된 샘플과 원본 샘플의 3D
차이를 직접 최소화한다:

    L = Σ‖recon(s_ij) − s_ij‖²  +  λ_c Σ‖min(0, SDF(p))‖²  +  λ_s Σ‖Δp‖²

- 첫 항: 정점별 가중 최소제곱. 각 정점이 자기에 투영된 샘플을 **모아서(gather)**
  갱신하므로 원자 연산이 필요 없다. 샘플을 (카드, 쿼드 행) 으로 정렬해 두고
  오프셋 배열로 구간을 읽는다.
- 둘째 항: 논문의 collision 손실 그대로. 두상 VDB 를 `vdb` 로 바인딩해
  `worldSample`/`worldGradient` 로 밀어낸다.
- 셋째 항: 스트립 행 방향 라플라시안. 샘플이 거의 안 투영된 정점이 혼자
  튀는 것을 막는다(논문은 이미지 손실이 이 역할을 암묵적으로 했다).

tangent 는 복원 지오메트리의 차분으로 정한다(논문의 L_match 가 결국 이걸
강제한다). z 오프셋은 논문처럼 고정. 폭 w 는 클러스터 밀도에서 정하고 최적화하지
않는다. **잃는 것**: 실루엣(dice)과 깊이 순서를 직접 맞추지 않는다. 대신 평가
단계에서 coverage 오차로 얼마나 잃었는지 수치로 본다.

### OpenCL 커널을 쓰는 방식

- `@`-바인딩 스니펫 모드(`usecode=1`, `atbinding=1`). 커널 원문은 팩 안
  `ocl/*.cl` 에 두고 툴이 `kernelcode` 로 넣는다. 파일이 원본이고 노드는 복사본.
- 배열 어트리뷰트(`float[]`)로 스트랜드 96차원 특징, 디스크립터, 오프셋을 넘긴다.
  detail int 배열 `cluster_start[]`/`cluster_count[]` 가 정렬된 스트랜드의 구간이다.
- 두 번째 입력의 지오메트리는 `input=1` 로 읽기 전용 바인딩한다(중심 스트랜드,
  두상 VDB).
- 정렬(`sort`)·구간 계산(detail wrangle, 40K 루프는 VEX 로 충분)·리샘플 등 준비는
  일반 노드로 한다. 무거운 것만 OpenCL 이다.

## 파이프라인 노드 (툴이 만드는 것)

한 geo 안에 단계별 서브네트워크를 만든다. 이름은 역할이 드러나게, 코멘트는 영어.

```
strands_in ─ resample(32) ─ prune(40K) ─┐
head_in ─ normals ─ vdb ─────────────────┤
                                         ▼
[cluster]   strand_features(VEX) → kmeans_init → foreach{ ocl_assign · ocl_update } → sort → cluster_ranges
[cards]     ocl_frames_and_widths(후보 20) → ocl_pick_root_normal → card_strips(VEX/ocl)
[project]   ocl_project_to_card → uv/z/tangent 점 어트리뷰트
[textures]  ocl_uv_occupancy → kmeans(공유 커널) → texture_id
[optimize]  foreach{ ocl_gather_fit · ocl_collide · ocl_smooth } (Solver)
[bake]      uv-space tubes → Karma → tangent/depth/alpha/AO EXR
[extras]    crossed_cards · hair_cap
[eval]      12뷰 렌더 → PSNR/coverage,  ocl_chamfer,  haircardgen 기준선
```

## 노출 파라미터

원칙: **툴 인자 ⊆ 네트워크 파라미터**. 툴은 값을 노드 파라미터에 걸고, 네트워크는
MCP 없이도 그 파라미터로 다시 쿡된다. OpenCL 커널의 상수는 `#bind parm` 으로
써서 스페어 파라미터가 되게 하고(`uipromote`), 단계 서브넷 상단에 채널 참조로
승격한다. 커널 안에 숫자를 굳히지 않는다.

노출하는 것과 노출하지 않는 것의 기준: **결과의 모양·예산·품질을 바꾸는 것**은
노출하고, 알고리즘이 스스로 정할 수 있는 것(정렬 키, 오프셋 배열, 프레임 계산의
수치 안정화 상수)은 숨긴다.

| 단계 | 파라미터 | 기본 | 왜 노출하나 |
|---|---|---|---|
| 입력 | `strand_count` | 40000 | 간벌 목표. 원본이 10만이면 여기서 줄인다. 시간·품질 예산 |
| 입력 | `samples` (ns) | 32 | 카드 행 수(nq = ns−1)와 텍스처 곡선 해상도가 여기 묶인다 |
| 입력 | `root_push_depth`, `root_push_length` | 3 mm, 0.12 | 모근 구간을 두상 노멀 반대로 밀어 넣는다(사용자 요청). 카드가 두피 아래에서 시작해 뿌리가 비지 않는다. length 는 curveu 기준 감쇠 구간 |
| 클러스터 | `num_cards` (nc) | 200 | 논문의 핵심 예산. 20 이면 깨지고 800 이면 무겁다(Fig. 16) |
| 클러스터 | `iterations`, `seed` | 20, 0 | 수렴·재현성. seed 를 바꾸면 카드 배치가 바뀐다 |
| 클러스터 | `root_weight` | 1.0 | 뿌리 샘플 가중. 두피 위 카드 배치를 촘촘하게 하고 싶을 때 |
| 카드 | `root_normal_candidates` | 20 | 논문 값. 늘리면 초기 방향이 좋아지고 느려진다 |
| 카드 | `width_margin`, `width_min` | 0, 1 mm | 폭 W 에 여유·하한. 카드가 스트랜드를 살짝 넉넉히 덮게 |
| 카드 | `crossed_cards`, `crossed_quads` | off, 15 | 4.6절. 짧은 머리·코일리에서 켠다 |
| 텍스처 | `num_textures` (nt) | 32 | 아틀라스 예산 (2048² 에 512×256 × 32) |
| 텍스처 | `descriptor_res` | 16×64 | LPIPS 대신 쓰는 점유 격자 해상도. 실측 후 고정할 수도 |
| 최적화 | `iterations`, `step` | 200, 0.5 | 수렴 vs 시간. 논문도 200 에포크 |
| 최적화 | `collision_weight`, `collision_margin` | 1e5 상당, 2 mm | 두상 뚫림. margin 은 카드 두께감 |
| 최적화 | `smooth_weight` | 0.1 | 카드 구김 억제. 너무 크면 스트랜드를 못 따라간다 |
| 최적화 | `pin_roots` | on | 뿌리 행을 두피에 고정. 끄면 카드가 떠오를 수 있다 |
| 베이크 | `texture_res`, `atlas_layout` | 512×256, 4×8 | 엔진 요구에 맞춘다 |
| 베이크 | `strand_width` | 논문의 w_i | 렌더 폭. 밀도감을 정한다 |
| 베이크 | `maps` | tangent, depth, alpha, AO | 엔진이 안 쓰는 맵은 뺀다 |
| 캡 | `hair_cap`, `cap_offset`, `root_length` | off, 0.5 mm, 5 mm | 4.6절. ε_cap, ε_root |
| 평가 | `views`, `eval_res` | 12, 256 | 논문 설정. 기준선과 같은 값으로 |

숨기는 것: 정렬 키, `cluster_start/count` 오프셋, Bishop 프레임의 특이점 처리
임계값, k-means 빈 클러스터 재시드 규칙, 디스크립터 정규화. 이런 것은 노드
안에서 정하고 코멘트로 설명한다.

## 툴 (계획)

| 툴 | 하는 일 | 돌려주는 것 |
|---|---|---|
| `haircard_prepare` | 입력 스트랜드·두상을 받아 리샘플·간벌·VDB 준비 | 스트랜드 수, 샘플 수, 길이 통계 |
| `haircard_cluster` | k-means 네트워크 생성·쿡 | 클러스터 크기 히스토그램, 평균 γ, 빈 클러스터 수 |
| `haircard_fit_cards` | 프레임·폭·루트 노멀 → 카드 스트립 | 카드별 투영 오차 통계, 폭 통계 |
| `haircard_project` | 스트랜드 → uv/z | uv 범위, z 오프셋 통계 |
| `haircard_reduce_textures` | 디스크립터 k-means → texture_id | 텍스처별 카드 수 |
| `haircard_optimize` | 최소제곱 Solver 루프 | 반복별 잔차, 충돌 정점 수 |
| `haircard_bake` | 텍스처 렌더 | 파일 경로, 해상도 |
| `haircard_evaluate` | 지표 계산, `haircardgen` 기준선과 나란히 | PSNR/coverage/chamfer 표 |

각 툴은 `@undoable`, 노드에 `comment`, 결과는 요약 수치(제2원칙). 전체를 한 번에
짜는 `haircard_pipeline` 은 단계 툴이 검증된 뒤에 얹는다.

## 비교 기준: haircardgen

`haircardgen` 은 (Hair Curves, Skin) 을 받아 `numcards` 로 클러스터링(클러스터
위치 `clustercurveu`), 방향 스무딩, 폭 방법, 길이 분할, UV 생성을 한다. 우리와
같은 nc 로 만들고 같은 12뷰로 렌더해 지표를 나란히 놓는다. 논문 Table 1 의
UE 열에 해당하는 자리다.

## 실측으로 확인한 것 (2026-09-22, `/obj/haircard_dev`)

1·2단계(클러스터링 → 카드 초기화)를 개발용 네트워크에서 끝까지 돌렸다. 입력은
`hair_bob_v2` 의 10만 스트랜드를 40,160 개로 간벌, 32 샘플.

| 사실 | 뜻 |
|---|---|
| 내장 `cluster` SOP 는 **점 순서를 클러스터별로 재정렬**한다 | `point(1,"cluster",@primnum)` 식 인덱스 대응은 틀린다. 뿌리 점에 `strand_id` 를 실어 `findattribval` 로 되찾는다. 이 버그는 뷰포트에선 안 보였다 — 인접 인덱스가 공간적으로 붙어 있어 "구간 = 클러스터"가 그럴싸했다. 수치(뿌리 퍼짐 10 cm)가 잡아냈다 |
| `cluster` SOP, 컨트롤 어트리뷰트 8개(vec3) × 200 클러스터 × 20 반복, k-means++ | 40K 점에 **9.9 s**. 결과는 크기 56–369, 빈 클러스터 0. 당장은 충분하고, 더 빨라야 하면 OpenCL 판을 만든다 |
| `sort` SOP 의 점 정렬은 프림 정렬 **이전** 순서를 따른다 | 프림을 클러스터로 정렬한 뒤 "By Vertex Order" Sort 를 하나 더 둬야 `p*ns+j` 인덱싱이 선다. `cluster_ranges` 가 `points_contiguous` 로 검증한다 |
| OpenCL SOP 는 **없는 어트리뷰트를 바인딩하지 못한다** ("Invalid attribute") | 커널이 쓸 어트리뷰트는 앞 wrangle 이 0 으로 만들어 둔다. 기본 Bindings 멀티팜의 빈 항목도 지워야 한다(`bindings=0`, 아니면 "Binding named '' has invalid name") |
| `#bind detail x int[] input=1`, `#bind prim p int[] name=topo:primpoints input=1`, `#bind point P float3 input=2` 전부 동작 | VEX 로 같은 값을 계산해 차이 ≈ 1e-9 로 확인했다 |
| 카드 방향 탐색 커널: 4000 작업 항목(200 × 20 후보), 소속 샘플 × 이웃 쿼드 2개 거리 | **0.94 s**(컴파일 포함). 클러스터별 최소 투영 오차 평균 1.9 mm |
| Houdini 폴리곤은 **시계 방향 감기가 앞면** | `[L R R' L']` 쿼드의 기하 노멀은 프레임 노멀의 반대(−n). 뿌리에서 바깥 방향과 비교해 감기를 정한다. 현재 "바깥" = 전체 헤어 bbox 중심 반대 — 가르마 근처 몇 장이 아직 뒤집힌다. 두상 표면 노멀로 바꿔야 한다 |
| Group Expression SOP 의 스니펫은 **식 하나**다 | 문장(`int s[] = ...;`)을 넣으면 컴파일 에러. 배열 인덱싱이 필요하면 wrangle 로 |

## 실측으로 확인할 것 (구현하며 채운다)

- OpenCL SOP + For-Each 피드백 + Compiled Block 조합이 GPU 에 데이터를 유지하는가,
  반복당 시간은 얼마인가.
- `float[]` 배열 어트리뷰트 바인딩의 실제 레이아웃(오프셋 배열 + 데이터 배열).
- uv 점유 디스크립터가 LPIPS 의 자리를 얼마나 대신하는가 — 같은 텍스처로 묶인
  카드들이 눈으로 봐도 비슷한가.
- 지오메트리 최소제곱이 논문의 이미지 손실 대비 coverage 를 얼마나 잃는가.
- 텍스처 베이크에 Karma 와 COP 중 어느 쪽이 맞는가(COP 의 지오메트리
  래스터라이즈 노드 유무).
