"""Measure node type schemas and dump them as JSONL.

A tool that builds the "channel A" agreed with khouwledge (the Houdini documentation knowledge base). It extracts what is not
in the documentation - real parameter names, default values, conditional enable expressions, distribution source - from a live
Houdini and hands it over.

Run:
    "$HFS/bin/hython" scripts/dump_node_schemas.py --category Sop --out dist

    --category  Category to extract. Can be given several times. If omitted, only Sop.
    --out       Output directory. <category>.jsonl.gz and manifest.json are created.
    --limit     Only the first N. For verification.
    --no-create Do not create nodes. Fast, but component names are derived values and input/output
                labels are missing.

The reason for creating nodes is component names. A template gives a vector only as a tuple (`rad`), and
the real names (`rad1`, `rad2`) must be derived with namingScheme, which is a heuristic.
If wrong, it would confidently report parameter names that do not exist, so nodes are actually created,
checked, and any mismatch with the derived values is left in the manifest.

**Do not run this in a GUI session.** It creates and deletes thousands of nodes, which ruins the user's scene and
Undo stack. Use it only with hython in an empty scene.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import sys
import time
from pathlib import Path
from typing import Any

import hou

SCHEMA = "houdini-observed/1"

# Component suffixes of vector parameters. namingScheme returns one of these.
SUFFIX = {
    "Base1": lambda i: str(i + 1),
    "XYZW": lambda i: "xyzw"[i],
    "XYWH": lambda i: "xywh"[i],
    "UVW": lambda i: "uvw"[i],
    "RGBA": lambda i: "rgba"[i],
    "MinMax": lambda i: ("min", "max")[i],
    "MaxMin": lambda i: ("max", "min")[i],
    "StartEnd": lambda i: ("start", "end")[i],
    "BeginEnd": lambda i: ("begin", "end")[i],
}

# Parent network where nodes of each category can be created. (parent path, container type to create)
CONTAINERS = {
    "Sop": ("/obj", "geo"),
    "Object": ("/obj", None),
    "Dop": ("/obj", "dopnet"),
    "Top": ("/obj", "topnet"),
    "Chop": ("/obj", "chopnet"),
    "Cop": ("/obj", "cop2net"),
    "Cop2": ("/obj", "cop2net"),
    "Driver": ("/out", None),
    "Lop": ("/stage", None),
    "Vop": ("/mat", None),
    "Shop": ("/shop", None),
}


def expand_components(template: Any) -> tuple[list[str], str | None]:
    """Derive component names from a template. (names, scheme used)."""
    count = template.numComponents()
    if count <= 1:
        return [template.name()], None
    getter = getattr(template, "namingScheme", None)
    if getter is None:
        return [template.name()], None
    scheme = str(getter()).rsplit(".", 1)[-1]
    maker = SUFFIX.get(scheme)
    if maker is None:
        return [template.name()], scheme
    return [template.name() + maker(i) for i in range(count)], scheme


def classify_origin(node_type: Any, hfs: str) -> dict[str, Any]:
    """Tell the distribution source apart.

    A simple classification where definition() being None means built-in does not work. Many of SideFX's official
    nodes are distributed as HDAs inside $HFS ($HFS/houdini/otls/OPlib*.hda), so to tell them
    from external packages the library path must be examined.
    """
    definition = node_type.definition()
    if definition is None:
        return {"source": "builtin_compiled", "library": None}

    path = definition.libraryFilePath().replace("\\", "/")
    if "sidefx_packages" in path:
        source = "package_hda"
    elif path.startswith(hfs):
        source = "builtin_hda"
    else:
        source = "user_hda"
    return {"source": source, "library": path, "library_name": path.rsplit("/", 1)[-1]}


# UI-only templates that hold no value. They do not appear in a real node's parms().
UI_ONLY = ("Separator", "Label", "FolderSet")

MULTIPARM_FOLDERS = (
    "MultiparmBlock",
    "ScrollingMultiparmBlock",
    "TabbedMultiparmBlock",
)


def is_multiparm(entry) -> bool:
    """Whether it is a multiparm block. Parameters inside it have # in their names."""
    getter = getattr(entry, "folderType", None)
    if getter is None:
        return False
    try:
        return str(getter()).rsplit(".", 1)[-1] in MULTIPARM_FOLDERS
    except hou.OperationFailed:
        return False


def walk_templates(entries, folder: tuple[str, ...] = (), inside_multiparm: bool = False):
    """Walk down the folder hierarchy and yield (folder path, template, is multiparm)."""
    for entry in entries:
        if entry.type() == hou.parmTemplateType.Folder:
            if is_multiparm(entry):
                # The multiparm folder itself is the real parameter holding the instance count.
                yield "/".join(folder), entry, False
            yield from walk_templates(
                entry.parmTemplates(),
                folder + (entry.label(),),
                inside_multiparm or is_multiparm(entry),
            )
        else:
            yield "/".join(folder), entry, inside_multiparm


def describe_template(
    template: Any, folder: str, order: int, multiparm: bool = False
) -> list[dict[str, Any]]:
    """Unfold one parameter template into per-component records."""
    default_getter = getattr(template, "defaultValue", None)
    default = default_getter() if default_getter else None

    menu = None
    if hasattr(template, "menuItems"):
        try:
            items = list(template.menuItems() or [])
        except hou.OperationFailed:
            items = []
        if items:
            labels = list(template.menuLabels() or [])
            menu = [
                {"value": v, "label": labels[i] if i < len(labels) else v}
                for i, v in enumerate(items)
            ]

    conditionals = None
    getter = getattr(template, "conditionals", None)
    if getter:
        try:
            raw = getter()
        except hou.OperationFailed:
            raw = None
        if raw:
            conditionals = {str(k).rsplit(".", 1)[-1]: v for k, v in raw.items()}

    names, scheme = expand_components(template)
    records = []
    for index, name in enumerate(names):
        record: dict[str, Any] = {
            "name": name,
            "label": template.label(),
            "type": type(template).__name__.replace("ParmTemplate", "").lower(),
            "order": order,
        }
        if folder:
            record["folder"] = folder
        if isinstance(default, (tuple, list)):
            record["default"] = default[index] if index < len(default) else None
        elif default is not None:
            record["default"] = default
        if len(names) > 1:
            record["tuple"] = template.name()
            record["component"] = index
            record["naming_scheme"] = scheme
        if menu:
            record["menu"] = menu
        if conditionals:
            record["conditionals"] = conditionals
        if multiparm:
            # The # in the name is replaced with the instance number. A real node gets as many of them
            # as there are instances, so if the block is empty, parms() has none.
            record["multiparm"] = True
        records.append(record)
    return records


def dump_type(node_type: Any, category: str, hfs: str, parent: Any | None) -> dict[str, Any]:
    """Schema of one node type. If parent is given, a node is created and measured."""
    entry: dict[str, Any] = {
        "schema": SCHEMA,
        "node_type": f"{category}/{node_type.name()}",
        "label": node_type.description(),
        "deprecated": bool(node_type.deprecated()),
        "hidden": bool(node_type.hidden()),
        "impl": str(node_type.source()).rsplit(".", 1)[-1],
        "inputs": {"min": node_type.minNumInputs(), "max": node_type.maxNumInputs()},
        "outputs": node_type.maxNumOutputs(),
    }
    entry.update(classify_origin(node_type, hfs))

    templates: list[dict[str, Any]] = []
    for order, (folder, template, multiparm) in enumerate(
        walk_templates(node_type.parmTemplateGroup().entries())
    ):
        if type(template).__name__.replace("ParmTemplate", "") in UI_ONLY:
            continue  # separators/labels have no value so they are not real parameters
        templates.extend(describe_template(template, folder, order, multiparm))
    entry["parms"] = templates

    if parent is None:
        return entry

    # Actually create it and check component names. Because the derivation is a heuristic.
    node = None
    try:
        node = parent.createNode(node_type.name())
    except hou.Error as exc:
        entry["create_failed"] = str(exc).splitlines()[0][:200]
        return entry

    try:
        actual = {p.name() for p in node.parms()}
        # For a multiparm with 0 instances it is normal to be absent in reality, so it is left out of the comparison.
        derived = {p["name"] for p in templates if not p.get("multiparm")}
        missing = sorted(derived - actual)
        # Among those only in reality, folders/switchers are UI structures and so noise.
        # Multiparm instances are derived like `closed#` -> `closed0`,
        # so it is normal for them to be absent from the template. If the prefix overlaps, it is not treated as noise.
        multi_stems = tuple(
            p["name"].split("#", 1)[0] for p in templates if p.get("multiparm") and "#" in p["name"]
        )
        extra = sorted(
            n for n in actual - derived
            if not n.startswith(("folder", "stdswitcher", "switcher"))
            and not (multi_stems and n.startswith(multi_stems))
        )
        if missing or extra:
            entry["name_mismatch"] = {"derived_only": missing[:40], "actual_only": extra[:40]}
        entry["parm_count_actual"] = len(actual)

        for attr, key in (("inputLabels", "input_labels"), ("outputLabels", "output_labels")):
            getter = getattr(node, attr, None)
            if getter:
                try:
                    labels = list(getter())
                except hou.OperationFailed:
                    labels = []
                if labels:
                    entry[key] = labels
    finally:
        if node is not None:
            node.destroy()
    return entry


def make_parent(category: str) -> Any | None:
    """Create a parent network that fits the category. None if unknown (= skip node creation)."""
    spec = CONTAINERS.get(category)
    if spec is None:
        return None
    parent_path, container_type = spec
    parent = hou.node(parent_path)
    if parent is None:
        return None
    if container_type is None:
        return parent
    try:
        return parent.createNode(container_type, f"hmcp_dump_{category.lower()}")
    except hou.Error:
        return None


def dump_category(category: str, out_dir: Path, limit: int | None, create: bool) -> dict[str, Any]:
    hfs = hou.text.expandString("$HFS").replace("\\", "/").rstrip("/")
    types = hou.nodeTypeCategories()[category].nodeTypes()
    names = sorted(types)
    if limit:
        names = names[:limit]

    parent = make_parent(category) if create else None
    if create and parent is None:
        print(f"  [{category}] Could not create a parent network, skipping node creation")

    path = out_dir / f"{category.lower()}.jsonl.gz"
    started = time.time()
    failed: list[dict[str, str]] = []
    mismatches: list[dict[str, Any]] = []
    parm_total = 0

    with gzip.open(path, "wt", encoding="utf-8") as fh:
        for i, name in enumerate(names, 1):
            entry = dump_type(types[name], category, hfs, parent)
            parm_total += len(entry["parms"])
            if "create_failed" in entry:
                failed.append({"node_type": entry["node_type"], "error": entry["create_failed"]})
            if "name_mismatch" in entry:
                mismatches.append({"node_type": entry["node_type"], **entry["name_mismatch"]})
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
            if i % 200 == 0:
                print(f"  [{category}] {i}/{len(names)} ...", flush=True)

    if parent is not None and CONTAINERS[category][1] is not None:
        parent.destroy()

    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    return {
        "name": category,
        "file": path.name,
        "node_types": len(names),
        "parms": parm_total,
        "sha256": digest,
        "bytes": path.stat().st_size,
        "seconds": round(time.time() - started, 1),
        "created_nodes": bool(parent is not None),
        "failed": failed,
        "name_mismatches": mismatches,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--category", action="append", default=None)
    ap.add_argument("--out", default="dist")
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--no-create", action="store_true")
    args = ap.parse_args()

    categories = args.category or ["Sop"]
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    print(f"Houdini {hou.applicationVersionString()} / categories {', '.join(categories)}")
    results = []
    for category in categories:
        if category not in hou.nodeTypeCategories():
            print(f"  Unknown category: {category}")
            continue
        results.append(dump_category(category, out_dir, args.limit, not args.no_create))

    manifest = {
        "schema": SCHEMA,
        "houdini": hou.applicationVersionString(),
        "generated": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "categories": results,
    }
    (out_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    print()
    for r in results:
        print(f"  {r['name']:10s} types {r['node_types']:5d}  parms {r['parms']:7d}  "
              f"{r['bytes']/1024:7.0f}KB  {r['seconds']:6.1f}s  "
              f"failed {len(r['failed']):3d}  mismatched {len(r['name_mismatches']):3d}")
    print(f"\n  -> {out_dir / 'manifest.json'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
