// Project strand samples onto their own card (paper 4.3, Eq. 3) - explicit card texture.
//
// Work item = a point of the sorted strands (p*ns + j). In its own cluster's card strip, check
// only the quads near row j (2 triangles each) to find the closest point, and write
//   cuv  : card-local texture coordinate. The corner luv interpolated with barycentric weights -
//          card_strips sets luv metrically (u = 0.5 ± W_j/W_max), so the strand inside the
//          texture stays straight even if the width changes per row. The final vertex uv
//          (atlas [0,1]) is made by cards_final by moving into the texture_id cell
//   zoff : offset along the triangle normal n★ (the z of Eq. 3)
//   crow : row of the closest quad, ctri : triangle (0/1) of that quad, bary : barycentric inside that triangle
//   tan  : strand tangent t3D (direction to the next sample, the previous sample's direction at the endpoint)
// With these values, s = bary·(p0,p1,p2) + z·n★ must be restored exactly.
//
// Input 0 = sorted strands (the preceding node created the output attributes),
// input 1 = card corner points, sorted in the order pidx = card*2*ns + 2*row + side.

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

// Ericson 5.1.5. Returns the barycentric coordinates (wa, wb, wc) together with the closest point.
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

    // Tangent t3D
    float3 s_next = (j < ns - 1) ? @P.getAt(idx + 1) : s;
    float3 s_prev = (j > 0)      ? @P.getAt(idx - 1) : s;
    float3 tdir = (j < ns - 1) ? (s_next - s) : (s - s_prev);
    float tl = length(tdir);
    @tan.set(tl > 1e-9f ? tdir / tl : (float3)(0, -1, 0));

    // Closest among the triangles of the quads near row j. Where the strip bends, the perpendicular foot
    // moves to a neighboring row, so look at two rows above and below.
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
            // tri 0: L0 R0 R1  /  tri 1: L0 R1 L1  (same split as card_fit_error.cl)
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
