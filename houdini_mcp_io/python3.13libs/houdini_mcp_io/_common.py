"""Helpers shared by the io pack (no tools here).

Path expansion, sequence globbing and running `$HFS/bin` are handled by `_paths`, and creating and running
ROPs by `_rop` (pack independence - copied from base). Three things remain here.

1. **Format table** - which extension must be written by which route. This stops here the extensions for which `saveToFile`
   quietly lies.
2. **Verification** - geometry summary and comparison. Reopens the exported file and compares.
3. **Node common** - node resolution, comments, frame list.

hou API reference: https://www.sidefx.com/docs/houdini/hom/hou/index.html
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Iterable

import hou

from ._paths import MAX_SEQUENCE_FILES

# --------------------------------------------------------------------------
# Format table
# --------------------------------------------------------------------------

NATIVE_FORMATS = (".bgeo.sc", ".bgeo", ".geo", ".obj", ".ply", ".stl", ".vdb")
"""Extensions that `hou.Geometry.saveToFile()` **really** writes in that format.

Measured (Houdini 22.0.368): if given `.usd` / `.abc` / `.fbx` / `.gltf` / `.glb`
outside this list, saveToFile does not fail and writes ASCII `.geo` (PGEOMETRY V5). A fake file with only the
extension changed is produced, and when reread in Houdini it is read by sniffing the content, so
even a round-trip check does not catch it. So it is blocked with an extension whitelist.
"""

LOSSY_FORMATS = (".obj", ".ply", ".stl", ".vdb")
"""Formats for which a different count after a round trip is normal.

- `.stl` is triangulated (box prims 6 -> 12).
- `.obj` / `.ply` lose most attributes.
- `.vdb` holds only volumes. Given polygons, an empty file comes out.

Reporting such differences as failures would be a false alarm. Instead they are marked `lossy` and the delta is
shown as is.
"""

DELEGATED_FORMATS = {
    ".usd": "export_usd",
    ".usda": "export_usd",
    ".usdc": "export_usd",
    ".usdz": "export_usd",
    ".abc": "export_alembic",
    ".fbx": "export_fbx",
    ".gltf": "export_gltf",
    ".glb": "export_gltf",
}
"""Extensions that have a dedicated tool each. write_geometry guides here."""

USD_SUFFIXES = (".usd", ".usda", ".usdc", ".usdz")
SCENE_SUFFIXES = (".hip", ".hipnc", ".hiplc", ".hipdef")


def suffix_of(path: Path) -> str:
    """Extension in lowercase. Something with two parts like `.bgeo.sc` is treated as one unit."""
    name = path.name.lower()
    if name.endswith(".bgeo.sc"):
        return ".bgeo.sc"
    return path.suffix.lower()


# --------------------------------------------------------------------------
# Node resolution
# --------------------------------------------------------------------------


def require_node(path: str) -> hou.Node:
    node = hou.node(path)
    if node is None:
        raise ValueError(
            f"No node at {path}. "
            f"Check the parent network with list_children first."
        )
    return node


def require_sop(path: str) -> hou.SopNode:
    node = require_node(path)
    if not isinstance(node, hou.SopNode):
        raise ValueError(
            f"{path} is a {node.type().category().name()} node, not a SOP. "
            f"Pass the path of a SOP that holds the geometry to export, e.g. /obj/castle/wall_body"
        )
    return node


def cooked_geometry(node: hou.SopNode) -> hou.Geometry:
    """Cook a SOP and take out the geometry. A cook failure passes the node error on as is."""
    try:
        node.cook()
    except hou.Error as exc:
        errors = " ".join(node.errors()) or str(exc)
        raise ValueError(
            f"Cannot export: cook of {node.path()} ({node.type().name()}) failed: "
            f"{errors} Fix the parameters and input connections, then call again."
        ) from exc

    geo = node.geometry()
    if geo is None:
        raise ValueError(
            f"{node.path()} has no geometry. "
            f"Check that its inputs are connected and that this SOP outputs geometry."
        )
    return geo


# --------------------------------------------------------------------------
# License
# --------------------------------------------------------------------------


def license_name() -> str:
    return str(hou.licenseCategory()).rsplit(".", 1)[-1]


def require_commercial(feature: str, tool_hint: str) -> None:
    """Filter out in advance exports that are blocked in Apprentice.

    Measured: running an Alembic ROP in Apprentice fails with "Alembic export is only supported
    in Houdini Core and Houdini FX versions", and an FBX ROP with "FBX export is not
    supported in Houdini Apprentice". Rather than create the node and fail, say so
    beforehand.
    """
    name = license_name()
    if name.startswith("Apprentice"):
        raise ValueError(
            f"The {name} license does not support {feature} export. "
            f"Use {tool_hint} instead, or open Houdini with a Core/FX/Indie license."
        )


# --------------------------------------------------------------------------
# Geometry summary and comparison
# --------------------------------------------------------------------------


def bbox_dict(bbox: hou.BoundingBox) -> dict[str, list[float]]:
    if not bbox.isValid():
        return {"min": [], "max": [], "size": [], "center": []}
    lo, hi, size, center = bbox.minvec(), bbox.maxvec(), bbox.sizevec(), bbox.center()
    return {
        "min": [lo[0], lo[1], lo[2]],
        "max": [hi[0], hi[1], hi[2]],
        "size": [size[0], size[1], size[2]],
        "center": [center[0], center[1], center[2]],
    }


def geometry_summary(geo: hou.Geometry) -> dict[str, Any]:
    """Summary to compare before and after export. Counts come from bulk counters to avoid a point loop."""
    return {
        "points": geo.pointCount(),
        "prims": geo.primCount(),
        "vertices": geo.vertexCount(),
        "point_attribs": sorted(a.name() for a in geo.pointAttribs()),
        "prim_attribs": sorted(a.name() for a in geo.primAttribs()),
        "vertex_attribs": sorted(a.name() for a in geo.vertexAttribs()),
        "detail_attribs": sorted(a.name() for a in geo.globalAttribs()),
        "bbox": bbox_dict(geo.boundingBox()),
    }


COUNT_KEYS = ("points", "prims", "vertices")
ATTRIB_KEYS = ("point_attribs", "prim_attribs", "vertex_attribs", "detail_attribs")


def compare_summaries(
    expected: dict[str, Any], actual: dict[str, Any]
) -> list[dict[str, Any]]:
    """The difference between what was to be exported and what was reread. An empty list means exactly the same."""
    issues: list[dict[str, Any]] = []
    for key in COUNT_KEYS:
        if expected[key] != actual[key]:
            issues.append(
                {"field": key, "expected": expected[key], "actual": actual[key]}
            )
    for key in ATTRIB_KEYS:
        lost = sorted(set(expected[key]) - set(actual[key]))
        if lost:
            issues.append({"field": key, "lost": lost})
    return issues


def verify_native_file(target: Path, expected: dict[str, Any]) -> dict[str, Any]:
    """Reread the written file in Houdini and compare.

    That a file was created guarantees nothing by itself. Actually open it and check that the point/prim
    counts and attributes are alive.
    """
    result: dict[str, Any] = {"reread": False, "verified": False}
    if not target.is_file():
        result["error"] = "The file was not created."
        return result

    check = hou.Geometry()
    try:
        check.loadFromFile(str(target))
    except hou.Error as exc:
        result["error"] = f"Could not re-read the file: {exc}"
        return result

    actual = geometry_summary(check)
    lossy = suffix_of(target) in LOSSY_FORMATS
    issues = compare_summaries(expected, actual)
    empty = actual["points"] == 0 and actual["prims"] == 0

    result.update(
        {
            "reread": True,
            "lossy": lossy,
            "empty": empty,
            "actual": {key: actual[key] for key in COUNT_KEYS},
            "mismatches": issues,
            # A lossless format passes only on an exact match. For a lossy format, triangulation and attribute
            # loss are normal, so the delta is only a reference. Either way **an empty file does not
            # pass** - even if the original was empty, exporting a file with
            # nothing in it has to be reported.
            "verified": (not empty) and ((not issues) if not lossy else True),
        }
    )
    if empty:
        result["note"] = (
            "The written file has no points or primitives. Check whether the source SOP is empty "
            "and whether the format can hold this geometry "
            "(.vdb holds only volumes, .stl only polygons)."
        )
    elif lossy and issues:
        result["note"] = (
            f"Counts changing on a round trip is normal for {suffix_of(target)} "
            f"(.stl triangulates, .obj/.ply lose attributes, .vdb holds only volumes). "
            f"mismatches is informational."
        )
    return result


# --------------------------------------------------------------------------
# Node creation common
# --------------------------------------------------------------------------


def require_comment(comment: str) -> None:
    if not comment or not comment.strip():
        raise ValueError(
            "comment is empty. Say in English what this node is for, "
            "concretely, e.g. 'Import scanned wall geometry from bgeo cache'."
        )


def set_comment(node: hou.Node, comment: str) -> None:
    """Set a comment and make it visible in the network view too."""
    node.setComment(comment.strip())
    node.setGenericFlag(hou.nodeFlag.DisplayComment, True)


def frame_list(window: tuple[float, float, float] | None) -> list[float] | None:
    """(start, end, step) as a frame list. Used to count the frames to verify.

    The range check was already done by `_rop.parse_range`.
    """
    if window is None:
        return None
    start, end, step = window
    frames: list[float] = []
    current = start
    while current <= end + 1e-6 and len(frames) <= MAX_SEQUENCE_FILES:
        frames.append(round(current, 6))
        current += step
    return frames


def truncate(items: Iterable[Any], limit: int) -> tuple[list[Any], int]:
    """Cut a list into (what to show, total count). To avoid burning model context."""
    collected = list(items)
    return collected[:limit], len(collected)
