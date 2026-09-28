// 카드 정점 최적화 (논문 4.5 의 조인트 최적화를 지오메트리 공간 최소제곱으로).
//
// 작업 항목 = 카드 코너 점 (card*2*ns + 2*row + side). 노드의 Iterations 로 반복.
// 각 코너는 자기가 속한 두 쿼드(행 row-1, row)에 투영된 샘플을 모아(gather)
//   recon = wa*a + wb*b + wc*c + z*n★      (Eq. 3, uv/z 고정)
//   res   = recon - s
// 의 잔차에 자기 무게 w 를 곱해 누적하고, Gauss-Newton 대각 스텝
//   delta = -step * Σ w·res / Σ w²
// 으로 움직인다. 샘플이 거의 없는 코너가 튀지 않게 행 방향 라플라시안을 더하고,
// 두상 SDF 안으로 들어가면 margin 까지 그라디언트 방향으로 밀어낸다(Eq. 8).
// 단, 모근은 일부러 두피 안으로 밀어 넣었으므로(roots_inward) 그 코너에 투영된
// 샘플들이 실제로 있는 깊이까지는 허용한다 - margin 은 min(margin, 샘플 SDF 최소).
// 뿌리 행은 pin_roots 로 고정할 수 있다.
//
// 입력 0 = 카드 코너 점, 입력 1 = (카드, 행) 키로 정렬된 샘플 + quad_start/count,
// 입력 2 = 두상 SDF VDB (이름 surface).

#bind point &P float3
#bind point card int
#bind point row int
#bind point side int
#bind detail quad_start int[] input=1
#bind detail quad_count int[] input=1
#bind point Ps float3 name=P input=1
#bind point bary float3 input=1
#bind point zoff float input=1
#bind point ctri int input=1
#bind vdb surface float input=2 xformtovoxel xformtoworld
#bind parm ns int val=32
#bind parm step float val=0.5
#bind parm smooth_weight float val=0.02
#bind parm collision_margin float val=0.002
#bind parm collision_weight float val=1.0
#bind parm pin_roots int val=1

@KERNEL
{
    int idx  = @elemnum;
    int k    = @card;
    int row  = @row;
    int side = @side;
    int ns   = @ns;
    int nq   = ns - 1;

    float3 P = @P;
    if (@pin_roots && row == 0) return;

    int base = k * 2 * ns;
    float3 g = (float3)(0, 0, 0);
    float  h = 0.0f;
    float  target_sdf_min = INFINITY;   // 이 코너의 샘플들이 실제로 있는 가장 깊은 곳

    for (int r = max(row - 1, 0); r <= min(row, nq - 1); r++) {
        int iL0 = base + 2 * r, iR0 = iL0 + 1, iL1 = iL0 + 2, iR1 = iL0 + 3;
        float3 L0 = @P.getAt(iL0), R0 = @P.getAt(iR0);
        float3 L1 = @P.getAt(iL1), R1 = @P.getAt(iR1);
        int q  = k * nq + r;
        int s0 = @quad_start.compAt(0, q);
        int cn = @quad_count.compAt(0, q);
        for (int i = 0; i < cn; i++) {
            int sidx = s0 + i;
            int tri  = @ctri.getAt(sidx);
            float3 w = @bary.getAt(sidx);
            int ia = iL0, ib = tri ? iR1 : iR0, ic = tri ? iL1 : iR1;
            float wt = (idx == ia) ? w.x : (idx == ib) ? w.y : (idx == ic) ? w.z : 0.0f;
            if (wt == 0.0f) continue;
            float3 a = L0, b = tri ? R1 : R0, c = tri ? L1 : R1;
            float3 n = normalize(cross(b - a, c - a));
            float3 recon = w.x * a + w.y * b + w.z * c + @zoff.getAt(sidx) * n;
            float3 target = @Ps.getAt(sidx);
            float3 res = recon - target;
            g += wt * res;
            h += wt * wt;
            target_sdf_min = min(target_sdf_min, @surface.worldSample(target));
        }
    }

    float3 delta = (h > 0.0f) ? -@step * g / (h + 1e-6f) : (float3)(0, 0, 0);

    // 행 방향 라플라시안: 샘플이 적은 코너가 혼자 튀는 것을 막는다
    if (row > 0 && row < ns - 1) {
        float3 Pm = @P.getAt(base + 2 * (row - 1) + side);
        float3 Pp = @P.getAt(base + 2 * (row + 1) + side);
        delta += @smooth_weight * (0.5f * (Pm + Pp) - P);
    }

    // 두상 충돌 (Eq. 8): margin 안쪽이면 그라디언트 방향으로 밀어낸다
    float3 Pn = P + delta;
    float sdf = @surface.worldSample(Pn);
    float margin = (h > 0.0f) ? min(@collision_margin, target_sdf_min) : @collision_margin;
    if (sdf < margin) {
        float3 gr = @surface.worldGradient(Pn);
        float gl = length(gr);
        if (gl > 1e-6f) delta += (margin - sdf) * @collision_weight * gr / gl;
    }

    @P.set(P + delta);
}
