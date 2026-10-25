"""Export tools: write through ROPs and always re-read the result to verify it.

Existing MCP implementations create a ROP, press the render button and return `{"ok": true}`.
The model cannot tell even if the file is empty. Here the file is reopened with a reader that fits each format
and the point/primitive counts are compared, and **if they do not match, it says they do not match.**

Everything written is a ROP (CLAUDE.md "outputs that go to disk are made with a ROP"). A ROP is
left in the scene with a name and a comment, so a person can later run the same output again with one button.
Foreground and background use the same ROP; only the way it runs differs.

| Format | ROP that writes | How it is verified |
|---|---|---|
| bgeo/geo/obj/ply/stl/vdb | `/out` Geometry ROP (`geometry`) | reread with `hou.Geometry.loadFromFile` |
| USD | `/stage` `usd_rop` (for a SOP, a `sopimport` is placed in front) | `Usd.Stage.Open` + prim/point comparison |
| Alembic | `/out` Alembic ROP (`alembic`) | `$HFS/bin/abcinfo` (no Python binding) |
| FBX | for OBJ `/out` `filmboxfbx`, for SOP the `rop_fbx` next to it | file signature + size |
| glTF | `/out` glTF ROP (`gltf`) | read the glTF JSON for mesh / POSITION counts |

`saveToFile` and the Geometry ROP accept `.usd` / `.abc` / `.fbx` / `.gltf` and still
write ASCII `.geo` as the content. A fake file with only the extension changed is produced, and when reread in Houdini
it is read by sniffing the content, so even a round-trip check does not catch it. So
`write_geometry` rejects those extensions and sends them to the dedicated tools.

The Apprentice license blocks Alembic and FBX export (confirmed by measurement). Rather than create the node and
fail, say so beforehand. glTF and USD work (for USD the extension is changed to
`.usdnc` - see usd.py).

Modules are split per format. Here are the native formats (`write_geometry`) and
`export_formats`; USD is in usd.py, and Alembic, FBX and glTF are in interchange.py.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Sequence


from houdini_mcp import tool, undoable

from . import _paths as paths
from . import _rop as rop
from ._common import (
    DELEGATED_FORMATS,
    NATIVE_FORMATS,
    USD_SUFFIXES,
    cooked_geometry,
    frame_list,
    geometry_summary,
    license_name,
    require_sop,
    suffix_of,
    verify_native_file,
)

MAX_REPORTED_FRAMES = 40
"""How many per-frame entries to put in the response. Putting in all 1000 frames only burns context."""

# --------------------------------------------------------------------------
# Native geometry formats
# --------------------------------------------------------------------------


def _reject_delegated(target: Path) -> None:
    suffix = suffix_of(target)
    if suffix in DELEGATED_FORMATS:
        raise ValueError(
            f"Do not write {suffix} with write_geometry. The Geometry ROP accepts this "
            f"extension but writes ASCII .geo content (a fake file with only the extension "
            f"changed). Use {DELEGATED_FORMATS[suffix]} instead."
        )
    if suffix not in NATIVE_FORMATS:
        raise ValueError(
            f"Cannot determine the format from extension {suffix!r} of {target.name}. "
            f"Supported extensions: {', '.join(NATIVE_FORMATS)}. "
            f"For USD/Alembic/FBX/glTF use export_usd / export_alembic / export_fbx / "
            f"export_gltf."
        )


@tool()
@undoable("Write geometry")
def write_geometry(
    path: str,
    file_path: str,
    comment: str,
    overwrite: bool = False,
    frame_range: Sequence[float] | None = None,
    verify: bool = True,
    background: bool = False,
) -> dict[str, Any]:
    """Write SOP geometry to a native format through a Geometry ROP and re-read it to verify.

    Creates (or reuses, if the name exists) a `<object>_<SOP>_geo` Geometry ROP in `/out`
    and cooks it. The ROP keeps its comment and stays in the scene, so the same output can
    be re-run later with one button.

    There are three ways to write geometry to disk, for different purposes.

    | Purpose | Tool |
    |---|---|
    | Put a File Cache in the SOP chain and read the cache back | `write_cache` |
    | Export a file (or sequence) and verify it by re-reading; the chain is untouched | `write_geometry` (this one) |
    | Bake a DOP simulation | `write_sim_cache` (dop package) |

    Verification: the written file is **re-read** and points, prims and attributes are
    compared. Each frame is compared with the SOP result of that frame
    (`geometryAtFrame`); differences go to verification.mismatches. For `.obj` / `.ply` /
    `.stl` / `.vdb` counts changing on a round trip is normal, so the result is marked
    lossy and only the deltas are shown.

    `.usd` / `.abc` / `.fbx` / `.gltf` are **rejected**: the Geometry ROP accepts those
    extensions but writes .geo content. Use export_usd / export_alembic / export_fbx /
    export_gltf to get a real file.

    Args:
        path: Path of the SOP node to export, e.g. /obj/castle/wall_body.
        file_path: Output path. Houdini variables such as $HIP are allowed (set on the ROP
            verbatim). Supported extensions: .bgeo.sc (recommended) / .bgeo / .geo / .obj /
            .ply / .stl / .vdb. With frame_range it must contain a frame token such as $F4,
            e.g. $HIP/geo/wall_body.$F4.bgeo.sc.
        comment: Comment for the created ROP; stored in the scene, so write it in English,
            e.g. "Bake wall geometry for layout, frames 1-24".
        overwrite: True to overwrite existing files; otherwise the call is rejected if any exists.
        frame_range: [start, end] or [start, end, step]. Default: the current frame only.
            The ROP's f1/f2 expressions ($FSTART/$FEND) are cleared and this value is set.
        verify: False skips the re-read; use only for very large caches.
        background: True cooks the same ROP in a separate hython process and returns
            immediately. Use it for long sequences (hundreds of frames), which would hit the
            main-thread time limit (120 s by default). The scene must have been saved once (to fix $HIP). A copy
            of the current session, including unsaved changes, is made in the job directory
            and that copy is cooked; the user's .hip is neither saved nor overwritten.
            Completion is not awaited and nothing is verified; check with job_status and
            probe_file.
    """
    node = require_sop(path)
    note = rop.require_comment(comment)
    window = rop.parse_range(frame_range)
    rop.guard_foreground(window, background, "write_geometry")

    _reject_delegated(paths.to_path(file_path))
    if window is not None and not paths.has_sequence_token(file_path):
        raise ValueError(
            f"frame_range was given but file_path has no frame token: {file_path!r}. "
            f"Every frame would overwrite the same file. Add $F4, "
            f"e.g. $HIP/geo/wall_body.$F4.bgeo.sc"
        )

    frames = frame_list(window)
    targets = (
        [paths.prepare_output(file_path, overwrite)]
        if frames is None
        else [paths.prepare_output(file_path, overwrite, frame) for frame in frames]
    )
    # Surface cook errors before running the ROP. A node error is easier to read than a ROP error.
    geo = cooked_geometry(node)

    driver = rop.ensure_rop(rop.out_network(), "geometry", rop.rop_name(node, "geo"), note)
    driver.parm("soppath").set(node.path())
    raw = rop.set_output(driver, "sopoutput", file_path)
    range_info = rop.set_range(driver, window)

    base = {
        "path": node.path(),
        "comment": node.comment(),
        "rop": driver.path(),
        "rop_comment": driver.comment(),
        "output": raw,
        "format": suffix_of(targets[0]),
        "frames": range_info,
    }

    if background:
        job = rop.launch(
            driver, f"export of {node.path()}", window,
            rop.expected_outputs(driver, "sopoutput", window),
        )
        return {**base, "job": job, "verified": False}

    rop.render_foreground(driver, f"export of {node.path()}")

    entries: list[dict[str, Any]] = []
    for index, target in enumerate(targets):
        entry: dict[str, Any] = {"file": target.as_posix(), **paths.file_stat(target)}
        if frames is not None:
            entry["frame"] = frames[index]
        if verify:
            source = geo if frames is None else node.geometryAtFrame(frames[index])
            entry["verification"] = verify_native_file(target, geometry_summary(source))
        entries.append(entry)

    verified = [e for e in entries if e.get("verification", {}).get("verified", True)]
    return {
        **base,
        "expected": {key: geometry_summary(geo)[key] for key in ("points", "prims", "vertices")},
        "frame_count": len(entries),
        "verified_frames": len(verified),
        "all_verified": len(verified) == len(entries),
        "total_bytes": sum(e.get("bytes", 0) for e in entries),
        "files": entries[:MAX_REPORTED_FRAMES],
        "truncated": max(0, len(entries) - MAX_REPORTED_FRAMES),
    }


@tool(affinity="any")
def export_formats() -> dict[str, Any]:
    """Tell which tool writes and reads each format and what works in this installation.

    Combines the license and `$HFS/bin` checks, so before trying an export or import you
    see at once what is possible (no more discovering an Apprentice block only after
    running the Alembic ROP). The `import` key is the reading side: which tool and reader
    node handles each extension.
    """
    name = license_name()
    apprentice = name.startswith("Apprentice")
    blocked = f"{name} license" if apprentice else None
    return {
        "license": name,
        "native": {
            "tool": "write_geometry",
            "rop": "/out geometry",
            "suffixes": list(NATIVE_FORMATS),
            "available": True,
            "verified_by": "re-read with hou.Geometry.loadFromFile",
        },
        "usd": {
            "tool": "export_usd",
            "rop": "/stage usd_rop (for a SOP, a sopimport goes in front)",
            "suffixes": [s for s in USD_SUFFIXES if s != ".usdz"],
            "available": True,
            "note": "Apprentice changes the USD ROP output extension to .usdnc." if apprentice else None,
            "verified_by": "pxr.Usd.Stage.Open",
            "usdchecker": paths.hfs_bin("usdchecker") is not None,
        },
        "alembic": {
            "tool": "export_alembic",
            "rop": "/out alembic",
            "suffixes": [".abc"],
            "available": not apprentice,
            "blocked_by": blocked,
            "verified_by": "$HFS/bin/abcinfo",
            "abcinfo": paths.hfs_bin("abcinfo") is not None,
        },
        "fbx": {
            "tool": "export_fbx",
            "rop": "For an OBJ, /out filmboxfbx; for a SOP, the rop_fbx next to it",
            "suffixes": [".fbx"],
            "available": not apprentice,
            "blocked_by": blocked,
            "verified_by": "file signature only (Houdini's geometry readers cannot read FBX)",
        },
        "gltf": {
            "tool": "export_gltf",
            "rop": "/out gltf",
            "suffixes": [".gltf", ".glb"],
            "available": True,
            "verified_by": "mesh and POSITION counts in the glTF JSON",
        },
        "import": {
            "geometry": {
                "tool": "import_geometry",
                "readers": {
                    ".abc": "alembic SOP",
                    ".usd/.usda/.usdc/.usdz": "usdimport SOP",
                    ".gltf/.glb": "gltf SOP (flattened geometry)",
                    "others (.bgeo.sc/.obj/.ply/.stl/.vdb ...)": "file SOP",
                },
            },
            "fbx_scene": {
                "tool": "import_fbx",
                "what": "camera, light and object hierarchy into an /obj subnet (hou.hipFile.importFBX)",
            },
            "fbx_character": {
                "tool": "import_character (rig package)",
                "what": "KineFX skeleton, skin and animation",
            },
            "scene": {"tool": "import_scene", "what": "merge nodes from another .hip"},
            "inspect_first": "probe_file",
        },
        "warning": (
            "hou.Geometry.saveToFile and the Geometry ROP accept .usd/.abc/.fbx/.gltf "
            "extensions but write ASCII .geo content, which is why write_geometry rejects "
            "them. The File SOP and loadFromFile cannot read .fbx."
        ),
    }
