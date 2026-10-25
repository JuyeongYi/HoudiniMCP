// Card vertex optimization (the joint optimization of paper 4.5, as least squares in geometry space).
//
// Work item = a card corner point (card*2*ns + 2*row + side). Iterated by the node's Iterations.
// Each corner gathers the samples projected onto the two quads it belongs to (rows row-1, row)
//   recon = wa*a + wb*b + wc*c + z*n★      (Eq. 3, uv/z fixed)
//   res   = recon - s
// accumulates the residual multiplied by its own weight w, and moves with the Gauss-Newton
// diagonal step
//   delta = -step * Σ w·res / Σ w²
// A row-direction Laplacian is added so corners with few samples do not jump, and if it goes
// inside the head SDF it is pushed along the gradient up to margin (Eq. 8).
// However, the hair roots were deliberately pushed into the scalp (roots_inward), so depth is
// allowed down to where the samples projected onto that corner actually lie - margin is
// min(margin, minimum sample SDF).
// The root row can be fixed with pin_roots.
//
// Input 0 = card corner points, input 1 = samples sorted by (card, row) key + quad_start/count,
// input 2 = head SDF VDB (named surface).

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
    float  target_sdf_min = INFINITY;   // The deepest place where this corner's samples actually lie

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

    // Row-direction Laplacian: keeps a corner with few samples from jumping on its own
    if (row > 0 && row < ns - 1) {
        float3 Pm = @P.getAt(base + 2 * (row - 1) + side);
        float3 Pp = @P.getAt(base + 2 * (row + 1) + side);
        delta += @smooth_weight * (0.5f * (Pm + Pp) - P);
    }

    // Head collision (Eq. 8): if inside the margin, push along the gradient direction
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
