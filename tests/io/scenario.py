"""houdini_mcp_io regression scenario. Runs inside hython.

The test launches this file as a hython subprocess and reads the last line of JSON it prints
to check it (same approach as tests/sop).

**Only houdini_mcp (the core) and houdini_mcp_io are put on PYTHONPATH.** This pins down here that the pack
does not import other tool packs (houdini_mcp_base included).

**Every registered tool is called, without exception.** A tool blocked by the license (Apprentice's
Alembic and FBX export) counts as called if the refusal message comes out as expected.
"""

from __future__ import annotations

import json
import sys
import tempfile
import time
import traceback
from pathlib import Path

MARKER = "IOTEST_JSON:"
"""The test reads only the one line that carries this prefix, because it is mixed with Houdini's own output."""

ASCII_FBX = """; FBX 7.4.0 project file
FBXHeaderExtension:  {
\tFBXHeaderVersion: 1003
\tFBXVersion: 7400
}
Definitions:  {
\tVersion: 100
\tCount: 2
\tObjectType: "Geometry" {
\t\tCount: 1
\t}
\tObjectType: "Model" {
\t\tCount: 1
\t}
}
Objects:  {
\tGeometry: 1000, "Geometry::tri", "Mesh" {
\t\tVertices: *9 {
\t\t\ta: 0,0,0,1,0,0,0,1,0
\t\t}
\t\tPolygonVertexIndex: *3 {
\t\t\ta: 0,1,-3
\t\t}
\t\tGeometryVersion: 124
\t}
\tModel: 2000, "Model::tri", "Mesh" {
\t\tVersion: 232
\t}
}
Connections:  {
\tC: "OO",1000,2000
\tC: "OO",2000,0
}
"""
"""A minimal ASCII FBX with a single triangle. Apprentice cannot write FBX, so it is made by hand.
importFBX brings this in as one geo object (measured). No SOP is created inside it -
the geometry connection is not enough in the minimal form. It is only for checking the hierarchy import."""


def _hip_state() -> dict:
    """State printed to see whether the user's .hip was overwritten by the background run."""
    import hashlib

    import hou

    path = Path(hou.hipFile.path())
    return {
        "path": hou.hipFile.path(),
        "digest": hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None,
        "mtime_ns": path.stat().st_mtime_ns if path.is_file() else None,
        "unsaved": hou.hipFile.hasUnsavedChanges(),
        "backup_dir": (path.parent / "backup").exists(),
    }


def main() -> int:
    import hou

    from houdini_mcp import get_registry
    from houdini_mcp.pack import register_pack

    registered = set(register_pack("houdini_mcp_io", load=True))
    call = {spec.name: spec.fn for spec in get_registry().all()}

    called: set[str] = set()
    errors: dict[str, str] = {}

    def run(tool_name: str, expect_error: str | None = None, **kwargs):
        """Call one tool and record that it was called.

        If expect_error is given, an exception containing that text is expected. In that case the message is returned.
        """
        try:
            result = call[tool_name](**kwargs)
        except Exception as exc:
            message = f"{type(exc).__name__}: {exc}"
            if expect_error is not None and expect_error in str(exc):
                called.add(tool_name)
                return {"error": str(exc)}
            errors[f"{tool_name}:{len(errors)}"] = message
            return None
        if expect_error is not None:
            errors[f"{tool_name}:{len(errors)}"] = f"Expected an exception but it succeeded ({expect_error})"
            return result
        called.add(tool_name)
        return result

    out: dict[str, object] = {"registered": sorted(registered)}
    out["base_imported"] = any(name.startswith("houdini_mcp_base") for name in sys.modules)
    tmp = Path(tempfile.mkdtemp(prefix="io_regression_"))
    hou.hipFile.save(str(tmp / "io_regression.hip"))
    out["license"] = str(hou.licenseCategory()).rsplit(".", 1)[-1]
    apprentice = out["license"].startswith("Apprentice")

    # --- Sources ------------------------------------------------------------
    castle = hou.node("/obj").createNode("geo", "castle")
    box = castle.createNode("box", "wall_box")
    wall = castle.createNode("xform", "wall_body")
    wall.setInput(0, box)
    wall.parm("ty").setExpression("$F*0.1")
    wall.setDisplayFlag(True)
    wall.setRenderFlag(True)
    empty = castle.createNode("null", "empty_out")  # no input = empty geometry

    formats = run("export_formats")
    out["formats"] = {"keys": sorted(formats), "gltf": formats["gltf"]["tool"]} if formats else None

    # --- write_geometry -----------------------------------------------------
    single = run("write_geometry", path=wall.path(), file_path=f"{tmp.as_posix()}/geo/wall.bgeo.sc",
                 comment="Regression single frame write")
    if single:
        rop_node = hou.node(single["rop"])
        out["write_single"] = {
            "all_verified": single["all_verified"], "points": single["expected"]["points"],
            "rop_type": rop_node.type().name() if rop_node else None,
            "rop_comment": rop_node.comment() if rop_node else None,
        }
    again = run("write_geometry", expect_error="overwrite", path=wall.path(),
                file_path=f"{tmp.as_posix()}/geo/wall.bgeo.sc", comment="Regression again")
    out["write_again"] = again
    usd_reject = run("write_geometry", expect_error="export_usd", path=wall.path(),
                     file_path=f"{tmp.as_posix()}/geo/wall.usd", comment="Regression bad ext")
    out["write_usd_reject"] = usd_reject
    seq = run("write_geometry", path=wall.path(), file_path=f"{tmp.as_posix()}/seq/wall.$F4.bgeo.sc",
              comment="Regression frames 3-5", frame_range=[3, 5])
    out["write_seq"] = {
        "files": sorted(p.name for p in (tmp / "seq").glob("*.bgeo.sc")),
        "all_verified": seq["all_verified"] if seq else None,
        "rop_reused": bool(seq and single and seq["rop"] == single["rop"]),
    }
    stl = run("write_geometry", path=empty.path(), file_path=f"{tmp.as_posix()}/geo/empty.stl",
              comment="Regression empty stl")
    out["write_empty"] = {"all_verified": stl["all_verified"] if stl else None}

    # The session is already "unsaved" because of the earlier tool calls (the test asserts this). The user's .hip must
    # stay as it is, and that marker must remain too.
    hip_before = _hip_state()
    # Set it with $HIP: after the background reads the copy, it must restore $HIP with setName, so that
    # it writes to tmp/bg (if it cannot restore, it writes under the job directory).
    bg = run("write_geometry", path=wall.path(), file_path="$HIP/bg/wall.$F4.bgeo.sc",
             comment="Regression background bake", frame_range=[1, 2], background=True,
             overwrite=True)
    out["hip_untouched"] = {"before": hip_before, "after": _hip_state()}
    if bg:
        job_file = Path(bg["job"]["job_file"])
        job = json.loads(job_file.read_text(encoding="utf-8"))
        out["background"] = {
            "job_keys": sorted(job),
            "pack": job["pack"],
            "kind": job["kind"],
            "frame_range": job["frame_range"],
        }
        # Wait briefly for the background hython to finish. If the license is lacking it may not
        # finish, so the test asserts only the shape of the job file, and completion is included for reference.
        deadline = time.time() + 150
        while time.time() < deadline:
            job = json.loads(job_file.read_text(encoding="utf-8"))
            if "finished" in job:
                break
            time.sleep(2)
        out["background"]["finished"] = "finished" in job
        out["background"]["returncode"] = job.get("returncode")
        out["background"]["files"] = sorted(p.name for p in (tmp / "bg").glob("*.bgeo.sc"))

    # --- export_usd ---------------------------------------------------------
    usd = run("export_usd", path=wall.path(), file_path=f"{tmp.as_posix()}/usdout/wall.usd",
              comment="Regression USD export", run_usdchecker=True)
    if usd:
        out["usd"] = {
            "verified": usd["verified"], "file": Path(usd["file"]).name,
            "license_note": usd["license_note"] is not None,
            "default_prim": usd["verification"].get("default_prim"),
            "up_axis": usd["verification"].get("up_axis"),
            "rop_type": hou.node(usd["rop"]).type().name(),
            "importer": usd["source"].get("importer"),
            "usdchecker": usd["verification"].get("usdchecker"),
        }
    # The sopimport default savepath ($HIP/usd/<node>.usd) sidecar must not appear.
    out["usd_sidecar"] = (tmp / "usd").exists()
    usd_anim = run("export_usd", path=wall.path(), file_path=f"{tmp.as_posix()}/usdout/wall_anim.usd",
                   comment="Regression USD range", frame_range=[1, 3])
    if usd_anim:
        out["usd_anim"] = {"start": usd_anim["verification"].get("start_time"),
                           "end": usd_anim["verification"].get("end_time"),
                           "verified": usd_anim["verified"]}
    if usd:
        usd_lop = run("export_usd", path=usd["source"]["importer"],
                      file_path=f"{tmp.as_posix()}/usdout/from_lop.usda", comment="Regression LOP export")
        out["usd_lop"] = {"verified": usd_lop["verified"]} if usd_lop else None
    run("export_usd", expect_error="usdzip", path=wall.path(),
        file_path=f"{tmp.as_posix()}/usdout/wall.usdz", comment="Regression usdz")
    empty_usd = run("export_usd", path=empty.path(), file_path=f"{tmp.as_posix()}/usdout/empty.usd",
                    comment="Regression empty USD")
    out["usd_empty"] = {"verified": empty_usd["verified"]} if empty_usd else None

    # --- export_gltf --------------------------------------------------------
    gltf = run("export_gltf", path=wall.path(), file_path=f"{tmp.as_posix()}/gltf/wall.glb",
               comment="Regression glTF export")
    if gltf:
        out["gltf"] = {"verified": gltf["verified"],
                       "triangles": gltf["verification"].get("triangles"),
                       "container": gltf["verification"].get("container")}
    # Regression: if a null in /obj comes after castle, the glTF ROP (objpath=/obj) writes only the last
    # root, the null, and ignores the Objects pattern, so the mesh count became 0 (measured on 22.0.368).
    marker = hou.node("/obj").createNode("null", "gltf_marker")
    gltf_obj = run("export_gltf", path=castle.path(), file_path=f"{tmp.as_posix()}/gltf/castle.gltf",
                   comment="Regression glTF object export")
    out["gltf_obj"] = (
        {"verified": gltf_obj["verified"],
         "meshes": gltf_obj["verification"].get("meshes"),
         "node_names": gltf_obj["verification"].get("node_names"),
         "objpath": hou.node(gltf_obj["rop"]).parm("objpath").eval()}
        if gltf_obj else None
    )
    # A subnet with several root objects must be refused because the ROP writes only one.
    props = hou.node("/obj").createNode("subnet", "gltf_props")
    for prop_name in ("prop_a", "prop_b"):
        props.createNode("geo", prop_name).createNode("box", "prop_box")
    multi = run("export_gltf", expect_error="root objects", path=props.path(),
                file_path=f"{tmp.as_posix()}/gltf/props.glb", comment="Regression multi-root subnet")
    out["gltf_multi_root"] = multi
    props.node("prop_b").destroy()
    single_root = run("export_gltf", path=props.path(), file_path=f"{tmp.as_posix()}/gltf/props.glb",
                      comment="Regression single-root subnet")
    out["gltf_single_root"] = (
        {"verified": single_root["verified"], "meshes": single_root["verification"].get("meshes")}
        if single_root else None
    )
    props.destroy()
    marker.destroy()

    # --- Alembic / FBX (refused on Apprentice) -------------------------------
    if apprentice:
        abc = run("export_alembic", expect_error="license", path=wall.path(),
                  file_path=f"{tmp.as_posix()}/abc/wall.abc", comment="Regression Alembic")
        fbx = run("export_fbx", expect_error="license", path=wall.path(),
                  file_path=f"{tmp.as_posix()}/fbx/wall.fbx", comment="Regression FBX")
        out["abc"] = {"refused": bool(abc and "error" in abc)}
        out["fbx"] = {"refused": bool(fbx and "error" in fbx)}
    else:
        abc = run("export_alembic", path=wall.path(), file_path=f"{tmp.as_posix()}/abc/wall.abc",
                  comment="Regression Alembic", frame_range=[1, 3])
        out["abc"] = {"verified": abc["verified"] if abc else None}
        fbx = run("export_fbx", path=wall.path(), file_path=f"{tmp.as_posix()}/fbx/wall.fbx",
                  comment="Regression FBX", convert_units=True, axis="yupright")
        out["fbx"] = {"verified": fbx["verified"] if fbx else None,
                      "scope": fbx["scope"] if fbx else None,
                      "binary": fbx["verification"].get("binary") if fbx else None}

    # --- probe_file ---------------------------------------------------------
    fbx_file = tmp / "in" / "tri.fbx"
    fbx_file.parent.mkdir(parents=True, exist_ok=True)
    fbx_file.write_text(ASCII_FBX, encoding="utf-8")
    bear = hou.text.expandString("$HFS/houdini/help/files/ifd_workflows/abc/bear_run.abc")
    probes = {}
    for label, target in (
        ("bgeo", f"{tmp.as_posix()}/geo/wall.bgeo.sc"),
        ("glb", f"{tmp.as_posix()}/gltf/wall.glb"),
        ("fbx", fbx_file.as_posix()),
        ("abc", bear),
        ("seq", f"{tmp.as_posix()}/seq/wall.$F4.bgeo.sc"),
    ):
        probe = run("probe_file", file_path=target)
        probes[label] = (
            {"kind": probe.get("kind"), "content": {
                key: probe.get("content", {}).get(key)
                for key in ("opened", "points", "triangles", "binary", "signature_ok", "shapes")
            }, "file_count": probe.get("file_count"), "note": probe.get("content", {}).get("note")}
            if probe else None
        )
    out["probe"] = probes

    # --- import_geometry / import_fbx / import_scene ------------------------
    imported = run("import_geometry", parent="/obj", file_path=f"{tmp.as_posix()}/gltf/wall.glb",
                   comment="Regression glb import", name="wall_glb_import")
    out["import_glb"] = (
        {"type": imported["type"], "points": imported["geometry"]["points"]} if imported else None
    )
    run("import_geometry", parent="/obj", file_path=f"{tmp.as_posix()}/geo/wall.bgeo.sc",
        comment="Regression bgeo import", name="wall_bgeo_import")
    fbx_reject = run("import_geometry", expect_error="import_fbx", parent="/obj",
                     file_path=fbx_file.as_posix(), comment="Regression fbx via geometry")
    out["import_fbx_reject"] = fbx_reject
    fbx_in = run("import_fbx", file_path=fbx_file.as_posix(), comment="Regression FBX scene import")
    if fbx_in:
        subnet = hou.node(fbx_in["subnet"]) if fbx_in["subnet"] else None
        out["import_fbx"] = {
            "subnet_name": subnet.name() if subnet else None,
            "comment": subnet.comment() if subnet else None,
            "counts": fbx_in["counts"],
            "total_points": fbx_in["total_points"],
        }

    other = tmp / "other.hip"
    current = hou.hipFile.path()
    hou.hipFile.save(str(current))
    hou.hipFile.clear(suppress_save_prompt=True)
    hou.node("/obj").createNode("geo", "merged_asset")
    hou.hipFile.save(str(other))
    hou.hipFile.load(current, suppress_save_prompt=True, ignore_load_warnings=True)
    merged = run("import_scene", file_path=other.as_posix())
    out["import_scene"] = {"total_added": merged["total_added"]} if merged else None

    out["called"] = sorted(called)
    out["uncalled"] = sorted(registered - called)
    out["errors"] = errors
    out["base_imported_end"] = any(name.startswith("houdini_mcp_base") for name in sys.modules)
    print(MARKER + json.dumps(out, ensure_ascii=False, default=str))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        traceback.print_exc()
        sys.exit(1)
