// 이긴 루트 노멀로 카드 프레임을 확정한다 (논문 4.2 의 두 번째 단계).
//
// 작업 항목 = 평균 스트랜드의 점 (k*ns + j). 자기 스트랜드의 Bishop 프레임을
// 다시 세우고(32 스텝, 무시할 만하다) 자기 행 j 의 폭만 소속 스트랜드에서 모아
// nrm / bnorm / halfwidth / tng 점 어트리뷰트에 쓴다. 이 어트리뷰트가 있어야
// 하므로 앞 노드가 0 으로 만들어 둔다 - OpenCL 은 어트리뷰트를 새로 만들지 못한다.
//
// width_mode: 0 = 논문처럼 행마다 폭 (Eq. 1, 기본), 1 = 카드 전체에서 하나의 폭 ->
// 직사각형 카드. 텍스처 u 는 어느 모드든 미터 기준(card_strips 참고)이라 곧다.
//
// ext: 첫 행과 끝 행의 접선 방향 연장량. 평균 스트랜드는 소속 뿌리들의 중심에서
// 시작하므로 그보다 뒤에 있는 뿌리(가르마 쪽)의 첫 구간이 카드 밖에 남는다.
// 가장 뒤쪽 뿌리까지(음수), 가장 긴 끝까지(양수) 카드를 늘린다. 논문은 이것을
// 최적화에 맡기지만 우리는 초기화에서 덮는다.
//
// 입력 0 = 평균 스트랜드(best_cand 점 어트리뷰트 포함), 입력 1 = 정렬된 스트랜드.
// 프레임 함수는 card_fit_error.cl 과 같다. 툴이 두 파일에 같은 헤더를 넣는다.

#bind point P float3
#bind point cluster int
#bind point sample int
#bind point best_cand int
#bind point &nrm float3 noread
#bind point &bnorm float3 noread
#bind point &tng float3 noread
#bind point &halfwidth float noread
#bind point &ext float noread
#bind detail cluster_start int[] input=1
#bind detail cluster_count int[] input=1
#bind point Ps float3 name=P input=1
#bind parm ns int val=32
#bind parm ncand int val=20
#bind parm width_margin float val=0.0
#bind parm width_min float val=0.001
#bind parm width_mode int val=0

#define MAXNS 48

float3 hc_perp(float3 t)
{
    float3 ax = fabs(t.x) < fabs(t.y)
        ? (fabs(t.x) < fabs(t.z) ? (float3)(1, 0, 0) : (float3)(0, 0, 1))
        : (fabs(t.y) < fabs(t.z) ? (float3)(0, 1, 0) : (float3)(0, 0, 1));
    return normalize(cross(t, ax));
}

float3 hc_rotate_to(float3 v, float3 from, float3 to)
{
    float3 axis = cross(from, to);
    float s = length(axis);
    float c = dot(from, to);
    if (s < 1e-7f) return v;
    axis /= s;
    return v * c + cross(axis, v) * s + axis * dot(axis, v) * (1.0f - c);
}

@KERNEL
{
    int k  = @cluster;
    int jj = @sample;
    int ns = min(@ns, MAXNS);

    float3 m[MAXNS], t[MAXNS];
    for (int j = 0; j < ns; j++) m[j] = @P.getAt(k * ns + j);
    for (int j = 0; j < ns - 1; j++) t[j] = normalize(m[j + 1] - m[j]);
    t[ns - 1] = t[ns - 2];

    float theta = M_PI_F * (float)@best_cand / (float)@ncand;
    float3 a0 = hc_perp(t[0]);
    float3 n  = cos(theta) * a0 + sin(theta) * cross(t[0], a0);

    // 행 jj 까지 프레임을 평행 이동
    for (int j = 0; j <= jj; j++) {
        if (j > 0) n = hc_rotate_to(n, t[j - 1], t[j]);
        n = normalize(n - t[j] * dot(n, t[j]));
    }
    float3 b = cross(t[jj], n);

    int start = @cluster_start.compAt(0, k);
    int cnt   = @cluster_count.compAt(0, k);

    // 행 jj 의 폭 (Eq. 1) 과 양 끝 행의 접선 방향 연장량
    float W = 0.0f;
    float ext = 0.0f;
    for (int i = 0; i < cnt; i++) {
        float3 s = @Ps.getAt((start + i) * ns + jj);
        float3 d = s - m[jj];
        W = max(W, fabs(dot(d, b)));
        if (jj == 0)      ext = min(ext, dot(d, t[jj]));   // 뒤쪽 뿌리: 음수
        if (jj == ns - 1) ext = max(ext, dot(d, t[jj]));   // 긴 끝: 양수
    }

    // 직사각형 카드: 모든 행의 폭을 다시 재서 최대를 쓴다. 행마다 프레임을 다시
    // 세워야 하므로 프레임 루프를 한 번 더 돈다 (32 × 소속 스트랜드, 무시할 만하다).
    if (@width_mode == 1) {
        float3 n2 = cos(theta) * a0 + sin(theta) * cross(t[0], a0);
        for (int j = 0; j < ns; j++) {
            if (j > 0) n2 = hc_rotate_to(n2, t[j - 1], t[j]);
            n2 = normalize(n2 - t[j] * dot(n2, t[j]));
            float3 b2 = cross(t[j], n2);
            for (int i = 0; i < cnt; i++) {
                float3 s = @Ps.getAt((start + i) * ns + j);
                W = max(W, fabs(dot(s - m[j], b2)));
            }
        }
    }
    W = max(W + @width_margin, @width_min);

    @nrm.set(n);
    @bnorm.set(b);
    @tng.set(t[jj]);
    @halfwidth.set(W);
    @ext.set(ext);
}
