// Fix the card frames with the winning root normal (the second step of paper 4.2).
//
// Work item = a point of the mean strand (k*ns + j). Rebuild its own strand's Bishop frame
// (32 steps, negligible), gather only the width of its own row j from the member strands and
// write it to the nrm / bnorm / halfwidth / tng point attributes. These attributes must
// exist, so the preceding node zeroes them beforehand - OpenCL cannot create attributes.
//
// width_mode: 0 = per-row width like the paper (Eq. 1, default), 1 = a single width for the
// whole card -> rectangular card. The texture u is metric in either mode (see card_strips),
// so it is straight.
//
// ext: extension of the first and last rows along the tangent. The mean strand starts at the
// center of its member roots, so the first segment of roots lying behind it (toward the part)
// is left outside the card. The card is stretched to the rearmost root (negative) and to
// the longest tip (positive). The paper leaves this to the optimization, but we cover it
// at initialization.
//
// Input 0 = mean strands (including the best_cand point attribute), input 1 = sorted strands.
// The frame function is the same as card_fit_error.cl. The tool puts the same header in both files.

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

    // Parallel-transport the frame up to row jj
    for (int j = 0; j <= jj; j++) {
        if (j > 0) n = hc_rotate_to(n, t[j - 1], t[j]);
        n = normalize(n - t[j] * dot(n, t[j]));
    }
    float3 b = cross(t[jj], n);

    int start = @cluster_start.compAt(0, k);
    int cnt   = @cluster_count.compAt(0, k);

    // Width of row jj (Eq. 1) and the tangent-direction extension of the two end rows
    float W = 0.0f;
    float ext = 0.0f;
    for (int i = 0; i < cnt; i++) {
        float3 s = @Ps.getAt((start + i) * ns + jj);
        float3 d = s - m[jj];
        W = max(W, fabs(dot(d, b)));
        if (jj == 0)      ext = min(ext, dot(d, t[jj]));   // Rear root: negative
        if (jj == ns - 1) ext = max(ext, dot(d, t[jj]));   // Long tip: positive
    }

    // Rectangular card: re-measure the width of every row and use the maximum. The frame has to be
    // rebuilt per row, so the frame loop runs once more (32 x member strands, negligible).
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
