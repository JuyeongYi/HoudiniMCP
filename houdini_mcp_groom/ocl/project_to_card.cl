// 스트랜드 샘플을 자기 카드에 투영한다 (논문 4.3, Eq. 3) - 명시적 카드 텍스처.
//
// 작업 항목 = 정렬된 스트랜드의 점 (p*ns + j). 자기 클러스터의 카드 스트립에서
// 행 j 근처 쿼드(2개 삼각형씩)만 검사해 최근접점을 찾고,
//   cuv  : 카드 로컬 텍스처 좌표. 코너의 luv 를 무게중심으로 보간한 값 - luv 는
//          card_strips 가 미터 기준(u = 0.5 ± W_j/W_max)으로 두므로 폭이 행마다
//          변해도 텍스처 안의 스트랜드는 곧다. 최종 버텍스 uv(아틀라스 [0,1])는
//          cards_final 이 texture_id 셀로 옮겨 만든다
//   zoff : 삼각형 노멀 n★ 방향 오프셋 (Eq. 3 의 z)
//   crow : 최근접 쿼드의 행, ctri : 그 쿼드의 삼각형(0/1), bary : 그 삼각형 안 무게중심
//   tan  : 스트랜드 접선 t3D (다음 샘플 방향, 끝점은 이전 샘플 방향)
// 을 쓴다. 이 값들로 s = bary·(p0,p1,p2) + z·n★ 가 정확히 복원돼야 한다.
//
// 입력 0 = 정렬된 스트랜드(출력 어트리뷰트는 앞 노드가 만들어 둠),
// 입력 1 = 카드 코너 점, pidx = card*2*ns + 2*row + side 순으로 정렬돼 있다.

#bind point P float3
#bind point &cuv float2 noread
#bind point &zoff float noread
#bind point &crow int noread
#bind point &ctri int noread
#bind point &bary float3 noread
#bind point &tan float3 noread
#bind point pointprims int[] name=topo:pointprims
#bind prim cluster int
#bind point Pc float3 name=P input=1
#bind point uvc float3 name=luv input=1
#bind parm ns int val=32

// Ericson 5.1.5. 최근접점과 함께 무게중심 좌표 (wa, wb, wc) 를 돌려준다.
float3 hc_closest_on_tri_bary(float3 p, float3 a, float3 b, float3 c, float3 *bary)
{
    float3 ab = b - a, ac = c - a, ap = p - a;
    float d1 = dot(ab, ap), d2 = dot(ac, ap);
    if (d1 <= 0.0f && d2 <= 0.0f) { *bary = (float3)(1, 0, 0); return a; }
    float3 bp = p - b;
    float d3 = dot(ab, bp), d4 = dot(ac, bp);
    if (d3 >= 0.0f && d4 <= d3) { *bary = (float3)(0, 1, 0); return b; }
    float vc = d1 * d4 - d3 * d2;
    if (vc <= 0.0f && d1 >= 0.0f && d3 <= 0.0f) {
        float v = d1 / (d1 - d3);
        *bary = (float3)(1.0f - v, v, 0); return a + ab * v;
    }
    float3 cp = p - c;
    float d5 = dot(ab, cp), d6 = dot(ac, cp);
    if (d6 >= 0.0f && d5 <= d6) { *bary = (float3)(0, 0, 1); return c; }
    float vb = d5 * d2 - d1 * d6;
    if (vb <= 0.0f && d2 >= 0.0f && d6 <= 0.0f) {
        float w = d2 / (d2 - d6);
        *bary = (float3)(1.0f - w, 0, w); return a + ac * w;
    }
    float va = d3 * d6 - d5 * d4;
    if (va <= 0.0f && (d4 - d3) >= 0.0f && (d5 - d6) >= 0.0f) {
        float w = (d4 - d3) / ((d4 - d3) + (d5 - d6));
        *bary = (float3)(0, 1.0f - w, w); return b + (c - b) * w;
    }
    float denom = 1.0f / (va + vb + vc);
    float v = vb * denom, w = vc * denom;
    *bary = (float3)(1.0f - v - w, v, w);
    return a + ab * v + ac * w;
}

@KERNEL
{
    int idx = @elemnum;
    int ns  = @ns;
    int j   = idx % ns;
    int prim = @pointprims.compAt(idx, 0);
    int k    = @cluster.getAt(prim);

    float3 s = @P;

    // 접선 t3D
    float3 s_next = (j < ns - 1) ? @P.getAt(idx + 1) : s;
    float3 s_prev = (j > 0)      ? @P.getAt(idx - 1) : s;
    float3 tdir = (j < ns - 1) ? (s_next - s) : (s - s_prev);
    float tl = length(tdir);
    @tan.set(tl > 1e-9f ? tdir / tl : (float3)(0, -1, 0));

    // 행 j 근처 쿼드들의 삼각형 중 최근접. 스트립이 굽는 곳에서 수직 발이 이웃
    // 행으로 넘어가므로 위아래 두 행씩 본다.
    int base = k * 2 * ns;
    float best = INFINITY;
    float2 bestuv = (float2)(0, 0);
    float  bestz  = 0.0f;
    float3 bestbary = (float3)(1, 0, 0);
    int    bestrow = 0, besttri = 0;
    int r0 = max(j - 2, 0), r1 = min(j + 1, ns - 2);
    for (int r = r0; r <= r1; r++) {
        float3 L0 = @Pc.getAt(base + 2 * r),     R0 = @Pc.getAt(base + 2 * r + 1);
        float3 L1 = @Pc.getAt(base + 2 * r + 2), R1 = @Pc.getAt(base + 2 * r + 3);
        float2 uL0 = @uvc.getAt(base + 2 * r).xy,     uR0 = @uvc.getAt(base + 2 * r + 1).xy;
        float2 uL1 = @uvc.getAt(base + 2 * r + 2).xy, uR1 = @uvc.getAt(base + 2 * r + 3).xy;
        for (int tri = 0; tri < 2; tri++) {
            // tri 0: L0 R0 R1  /  tri 1: L0 R1 L1  (card_fit_error.cl 과 같은 분할)
            float3 a = L0, b = tri ? R1 : R0, c = tri ? L1 : R1;
            float2 ua = uL0;
            float2 ub = tri ? uR1 : uR0;
            float2 uc = tri ? uL1 : uR1;
            float3 bary;
            float3 q = hc_closest_on_tri_bary(s, a, b, c, &bary);
            float d = distance(s, q);
            if (d < best) {
                best = d;
                bestuv = ua * bary.x + ub * bary.y + uc * bary.z;
                float3 nstar = normalize(cross(b - a, c - a));
                bestz = dot(s - q, nstar);
                bestbary = bary;
                bestrow = r; besttri = tri;
            }
        }
    }
    @cuv.set(bestuv);
    @zoff.set(bestz);
    @crow.set(bestrow);
    @ctri.set(besttri);
    @bary.set(bestbary);
}
