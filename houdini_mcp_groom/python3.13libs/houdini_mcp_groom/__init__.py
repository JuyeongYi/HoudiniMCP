"""General hair/groom inspection pack: strand statistics, groom-chain wiring validation, hair-card fit.

Only generic groom tools that work in any context live here. A specific paper's pipeline is
not hardened into step-by-step tools - the hair card extraction pipeline (Zheng et al.,
ACM TOG 44(6), 2025, arXiv:2505.18805) is baked into an HDA, and this pack checks its result
numerically. The `ocl/*.cl` kernels at the pack root are the originals that HDA uses.

Only module names are listed in TOOL_MODULES. register_pack loads them one by one in isolation,
so even if one module is broken the remaining tools are still registered.
"""

TOOL_MODULES: tuple[str, ...] = ("strands", "groom", "cards")
