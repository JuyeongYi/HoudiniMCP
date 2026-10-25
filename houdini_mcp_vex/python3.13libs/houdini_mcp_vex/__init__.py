"""VEX tools: write wrangles, compile-check VEX without nodes (vcc), look up VEX functions, diagnose OpenCL kernels.

Write VEX code, **compile it**, and diagnose it. The key point is that validation
uses no nodes. Houdini ships the VEX compiler as an executable at `$HFS/bin/vcc`,
so you get diagnostics accurate down to line and column without touching the
scene. OpenCL kernels have no such standalone executable, so a node has to be
cooked to diagnose them - diagnose_opencl is that exception.

This pack does not import any other tool pack (including `houdini_mcp_base`) -
`_common.py` carries the path helpers it needs on its own.

    _common    path helpers (vcc include paths, OpenCL kernelfile) - only as much
               of houdini_mcp_base.paths as this pack uses, copied over (no tools)
    compiler   vcc discovery, invocation and diagnostic parsing (no tools)
    snippet    translator from wrangle @attribute syntax to plain VEX (no tools)
    helpdocs   extracts function summaries and argument names from the installed
               help zips (vex.zip, expressions.zip) - vcc gives only type
               signatures, with no names or summaries (no tools)
    validate   validate_vex - validation that creates no nodes (also cross-checks
               against inputs when they are given)
    wrangle    create_wrangle, update_wrangle, list_wrangles, diagnose_wrangle
    channels   auto-creation of spare parameters for ch()-family calls, reference
               checks, attribute statistics (no tools)
    typeinfo   checks whether new position/direction-like attributes made by a
               wrangle are missing type info - create_wrangle/update_wrangle
               reject them and point to create_attributes (no tools)
    reference  list_vex_contexts, vex_function_info (look up by name or query -
               absorbed search_vex_functions in 2026-09), expression_function_info -
               reference for the VEX/HScript expression languages themselves
    opencl     diagnose_opencl - OpenCL SOP kernel diagnostics

Modules are not imported here. register_pack reads TOOL_MODULES and loads them one
by one in isolation, so even if one module breaks the other tools still register.
Modules without tools are not listed - tool modules import them as needed.
"""

TOOL_MODULES = (
    "validate",
    "wrangle",
    "reference",
    "opencl",
)
