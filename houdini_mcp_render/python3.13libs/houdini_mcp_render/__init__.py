"""Render tools: configure Karma render settings, validate, render in the background, and read the result images.

The point of the pack is the last step. A render that just returns "done" cannot
tell you a frame came out black. These tools read the pixels back with
OpenImageIO when the render finishes, report per-channel statistics, and say so
if the image is black or contains NaN.

Module layout:

        settings   reads render settings through the UsdRender schema, the writable delegates
        configure  writes Karma Render Settings and verifies by reading back, AOV source list
        check      checks what is missing before launching a render
        run        renders a USD Render ROP with a background hython (cancel via base's cancel_job)
        result     reads images and produces statistics, AOVs, texture usage, thumbnails and comparisons

Progress is not in this pack. It writes a job file following the background job file convention, and base's
`job_status` reads it. Blocking ROP execution is handled by base's `run_rop`.

Modules starting with an underscore (_common, _paths, _rop, _usdrender, _image) are helpers and are not
listed here. Other tool packs (including houdini_mcp_base) are not imported.
Only what is listed in TOOL_MODULES is read by register_pack, in isolation.
"""

TOOL_MODULES = ("settings", "configure", "check", "run", "result")
