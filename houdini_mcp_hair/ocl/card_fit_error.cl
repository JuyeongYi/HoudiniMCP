// 카드 방향 탐색 (논문 4.2, Eq. 1-2). OpenCL SOP @-바인딩 스니펫.
//
// 작업 항목 = (클러스터 k, 루트 노멀 후보 c) 점 하나. 입력 0 은 그 작업 점들,
// 입력 1 은 클러스터로 정렬된 스트랜드(점은 p*ns+j 로 연속, cluster_start/count
// detail 배열 포함), 입력 2 는 평균 스트랜드(점 k*ns+j).
//
// 후보 c 의 루트 노멀로 Bishop 프레임을 평행 이동시켜 세우고, 바이노멀 방향
// 최대 편차로 폭 W_j 를 잡아 쿼드 스트립을 만든 뒤, 소속 스트랜드의 모든 샘플이
// 스트립에서 얼마나 떨어져 있는지(Eq. 2) 평균해 err 에 쓴다. 가장 작은 후보가
// 이긴다 - 논문처럼 반원 위 후보를 다 시험한다. 투영은 미분 불가라 탐색이다.

#bind point cluster int
#bind point cand int
#bind point &err float
#bind detail cluster_start int[] input=1
#bind detail cluster_count int[] input=1
#bind point Ps float3 name=P input=1
#bind point Pm float3 name=P input=2
#bind parm ns int val=32
#bind parm ncand int val=20
#bind parm width_margin float val=0.0
#bind parm width_min float val=0.001

#define MAXNS 48

// t 에 수직인 단위 벡터 하나. 성분이 가장 작은 축과 외적해 특이점을 피한다.
float3 hc_perp(float3 t)
{
    float3 ax = fabs(t.x) < fabs(t.y)
        ? (fabs(t.x) < fabs(t.z) ? (float3)(1, 0, 0) : (float3)(0, 0, 1))
        : (fabs(t.y) < fabs(t.z) ? (float3)(0, 1, 0) : (float3)(0, 0, 1));
    return normalize(cross(t, ax));
}

// from -> to 로 가는 최소 회전을 v 에 적용한다 (Rodrigues). Bishop 평행 이동.
float3 hc_rotate_to(float3 v, float3 from, float3 to)
{
    float3 axis = cross(from, to);
    float s = length(axis);
    float c = dot(from, to);
    if (s < 1e-7f) return v;          // 같은 방향(또는 정반대): 그대로 둔다
    axis /= s;
    return v * c + cross(axis, v) * s + axis * dot(axis, v) * (1.0f - c);
}

// 삼각형 abc 위에서 p 에 가장 가까운 점 (Ericson, Real-Time Collision Detection 5.1.5).
float3 hc_closest_on_tri(float3 p, float3 a, float3 b, float3 c)
{
    float3 ab = b - a, ac = c - a, ap = p - a;
    float d1 = dot(ab, ap), d2 = dot(ac, ap);
    if (d1 <= 0.0f && d2 <= 0.0f) return a;
    float3 bp = p - b;
    float d3 = dot(ab, bp), d4 = dot(ac, bp);
    if (d3 >= 0.0f && d4 <= d3) return b;
    float vc = d1 * d4 - d3 * d2;
    if (vc <= 0.0f && d1 >= 0.0f && d3 <= 0.0f) return a + ab * (d1 / (d1 - d3));
    float3 cp = p - c;
    float d5 = dot(ab, cp), d6 = dot(ac, cp);
    if (d6 >= 0.0f && d5 <= d6) return c;
    float vb = d5 * d2 - d1 * d6;
    if (vb <= 0.0f && d2 >= 0.0f && d6 <= 0.0f) return a + ac * (d2 / (d2 - d6));
    float va = d3 * d6 - d5 * d4;
    if (va <= 0.0f && (d4 - d3) >= 0.0f && (d5 - d6) >= 0.0f)
        return b + (c - b) * ((d4 - d3) / ((d4 - d3) + (d5 - d6)));
    float denom = 1.0f / (va + vb + vc);
    return a + ab * (vb * denom) + ac * (vc * denom);
}

// 쿼드(l0 r0 r1 l1)까지의 거리 = 두 삼각형 중 가까운 쪽.
float hc_dist_quad(float3 p, float3 l0, float3 r0, float3 l1, float3 r1)
{
    float3 q0 = hc_closest_on_tri(p, l0, r0, r1);
    float3 q1 = hc_closest_on_tri(p, l0, r1, l1);
    return min(distance(p, q0), distance(p, q1));
}

@KERNEL
{
    int k  = @cluster;
    int c  = @cand;
    int ns = min(@ns, MAXNS);

    float3 m[MAXNS], t[MAXNS], b[MAXNS];
    float  W[MAXNS];

    // 평균 스트랜드와 접선
    for (int j = 0; j < ns; j++) m[j] = @Pm.getAt(k * ns + j);
    for (int j = 0; j < ns - 1; j++) t[j] = normalize(m[j + 1] - m[j]);
    t[ns - 1] = t[ns - 2];

    // 루트 노멀 후보: t0 에 수직인 원 위, 반원을 ncand 등분 (n 과 -n 은 같은 카드)
    float theta = M_PI_F * (float)c / (float)@ncand;
    float3 a0 = hc_perp(t[0]);
    float3 n  = cos(theta) * a0 + sin(theta) * cross(t[0], a0);

    // Bishop 프레임: 접선 변화만큼 노멀을 평행 이동, 접선 성분 제거로 재직교화
    for (int j = 0; j < ns; j++) {
        if (j > 0) n = hc_rotate_to(n, t[j - 1], t[j]);
        n = normalize(n - t[j] * dot(n, t[j]));
        b[j] = cross(t[j], n);
    }

    int start = @cluster_start.compAt(0, k);
    int cnt   = @cluster_count.compAt(0, k);

    // 폭 (Eq. 1): 바이노멀 방향 편차의 최대
    for (int j = 0; j < ns; j++) W[j] = 0.0f;
    for (int i = 0; i < cnt; i++) {
        int base = (start + i) * ns;
        for (int j = 0; j < ns; j++) {
            float3 s = @Ps.getAt(base + j);
            W[j] = max(W[j], fabs(dot(s - m[j], b[j])));
        }
    }
    for (int j = 0; j < ns; j++) W[j] = max(W[j] + @width_margin, @width_min);

    // 투영 오차 (Eq. 2): 샘플 j 는 스트립 행 j 근처에만 투영되므로 이웃 쿼드만 본다
    float e = 0.0f;
    for (int i = 0; i < cnt; i++) {
        int base = (start + i) * ns;
        for (int j = 0; j < ns; j++) {
            float3 s = @Ps.getAt(base + j);
            float d = INFINITY;
            int r0 = max(j - 1, 0), r1 = min(j, ns - 2);
            for (int r = r0; r <= r1; r++) {
                d = min(d, hc_dist_quad(s,
                        m[r] - W[r] * b[r],         m[r] + W[r] * b[r],
                        m[r + 1] - W[r + 1] * b[r + 1], m[r + 1] + W[r + 1] * b[r + 1]));
            }
            e += d;
        }
    }
    @err.set(e / (float)max(cnt * ns, 1));
}
