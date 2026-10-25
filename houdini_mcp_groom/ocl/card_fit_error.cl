// Card orientation search (paper 4.2, Eq. 1-2). OpenCL SOP @-binding snippet.
//
// Work item = one point (cluster k, root normal candidate c). Input 0 holds those work points,
// input 1 holds the strands sorted by cluster (points contiguous as p*ns+j, including the
// cluster_start/count detail arrays), input 2 holds the mean strand (point k*ns+j).
//
// Parallel-transport the Bishop frame with candidate c's root normal, take the width W_j as the
// maximum deviation along the binormal and build a quad strip, then average how far all samples
// of the member strands are from the strip (Eq. 2) and write it to err. The smallest candidate
// wins - like the paper, all candidates on the half circle are tried. Projection is not
// differentiable, so this is a search.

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

// One unit vector perpendicular to t. Cross with the axis of the smallest component to avoid singularities.
float3 hc_perp(float3 t)
{
    float3 ax = fabs(t.x) < fabs(t.y)
        ? (fabs(t.x) < fabs(t.z) ? (float3)(1, 0, 0) : (float3)(0, 0, 1))
        : (fabs(t.y) < fabs(t.z) ? (float3)(0, 1, 0) : (float3)(0, 0, 1));
    return normalize(cross(t, ax));
}

// Apply the minimal rotation from -> to to v (Rodrigues). Bishop parallel transport.
float3 hc_rotate_to(float3 v, float3 from, float3 to)
{
    float3 axis = cross(from, to);
    float s = length(axis);
    float c = dot(from, to);
    if (s < 1e-7f) return v;          // Same direction (or exactly opposite): leave as is
    axis /= s;
    return v * c + cross(axis, v) * s + axis * dot(axis, v) * (1.0f - c);
}

// The point on triangle abc closest to p (Ericson, Real-Time Collision Detection 5.1.5).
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

// Distance to the quad (l0 r0 r1 l1) = the nearer of the two triangles.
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

    // Mean strand and tangents
    for (int j = 0; j < ns; j++) m[j] = @Pm.getAt(k * ns + j);
    for (int j = 0; j < ns - 1; j++) t[j] = normalize(m[j + 1] - m[j]);
    t[ns - 1] = t[ns - 2];

    // Root normal candidates: on the circle perpendicular to t0, the half circle split into ncand (n and -n are the same card)
    float theta = M_PI_F * (float)c / (float)@ncand;
    float3 a0 = hc_perp(t[0]);
    float3 n  = cos(theta) * a0 + sin(theta) * cross(t[0], a0);

    // Bishop frame: parallel-transport the normal by the tangent change, re-orthogonalize by removing the tangent component
    for (int j = 0; j < ns; j++) {
        if (j > 0) n = hc_rotate_to(n, t[j - 1], t[j]);
        n = normalize(n - t[j] * dot(n, t[j]));
        b[j] = cross(t[j], n);
    }

    int start = @cluster_start.compAt(0, k);
    int cnt   = @cluster_count.compAt(0, k);

    // Width (Eq. 1): the maximum of the deviation along the binormal
    for (int j = 0; j < ns; j++) W[j] = 0.0f;
    for (int i = 0; i < cnt; i++) {
        int base = (start + i) * ns;
        for (int j = 0; j < ns; j++) {
            float3 s = @Ps.getAt(base + j);
            W[j] = max(W[j], fabs(dot(s - m[j], b[j])));
        }
    }
    for (int j = 0; j < ns; j++) W[j] = max(W[j] + @width_margin, @width_min);

    // Projection error (Eq. 2): sample j projects only near strip row j, so only the neighboring quads are examined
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
