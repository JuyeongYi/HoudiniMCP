"""Read volume fields as statistics (never raw voxels).

Pyro and FLIP fields have millions of voxels. Sending them to the model as is just
burns context, so here we return **statistics only**.

It is split into two layers.

- `list_dop_fields` and `field_stats(deep=False)` use only `hou.Volume.volumeMin/Max/
  Average`. These are counted in one go on the C++ side, so they are cheap regardless of voxel count.
- `field_stats(deep=True)` takes the bytes with `allVoxelsAsString`, drops them in with
  `numpy.frombuffer`, and goes as far as a histogram and NaN count. Expensive on a large field.

Measured: a field with NaN mixed in makes `volumeAverage()` return NaN, and with Inf mixed in,
`volumeMax()` returns Inf. So divergence can be caught with the cheap layer alone.
"""

from __future__ import annotations

from typing import Any

import hou

from houdini_mcp import tool

from ._common import (
    require_dopnet,
    require_sim_object,
)
from ._state import (
    cheap_stats,
    deep_stats,
    field_names,
    field_volumes,
    memory_of,
    record_dict,
)

# Component names of a vector field. It is MAC staggered, so each component has a different resolution.
_COMPONENTS = ("x", "y", "z")


@tool()
def list_dop_fields(dopnet: str, name: str, include_temp: bool = False) -> dict[str, Any]:
    """List the volume fields of a simulation object: kind, resolution, voxel count, memory.

    No value statistics here; see which fields exist and how big they are first, then
    pick what to inspect with `field_stats`.

    Args:
        dopnet: DOP network path.
        name: Object name, e.g. smoke_container
        include_temp: Also include solver-internal temp fields (__tempfield_*).
    """
    net = require_dopnet(dopnet)
    obj = require_sim_object(net, name)

    fields = []
    total_voxels = 0
    total_memory = 0
    for field in field_names(obj, include_temp=include_temp):
        data = obj.findSubData(field)
        entry: dict[str, Any] = {
            "name": field,
            "data_type": data.dataType(),
            "memory_bytes": memory_of(data),
        }
        total_memory += entry["memory_bytes"]
        options = record_dict(data.options())
        for key in ("div", "divsize", "size", "t", "totalvoxels", "border"):
            if key in options:
                entry[key] = options[key]
        try:
            volumes = field_volumes(obj, field)
        except (ValueError, hou.Error):
            volumes = []
        if volumes:
            entry["components"] = len(volumes)
            entry["resolutions"] = [[int(v) for v in vol.resolution()] for vol in volumes]
            voxels = sum(
                int(r[0]) * int(r[1]) * int(r[2]) for r in entry["resolutions"]
            )
            entry["voxels"] = voxels
            total_voxels += voxels
            entry["voxel_size"] = [float(v) for v in volumes[0].voxelSize()]
        fields.append(entry)

    result: dict[str, Any] = {
        "dopnet": net.path(),
        "object": name,
        "frame": hou.frame(),
        "count": len(fields),
        "total_voxels": total_voxels,
        "total_memory_bytes": total_memory,
        "fields": fields,
    }
    if not fields:
        result["hint"] = (
            f"{name} has no volume fields. For geometry-based objects such as rigid bodies "
            f"or cloth, look at the subdata with dop_object_info."
        )
    else:
        result["next_steps"] = [
            f"Read values with field_stats('{net.path()}', '{name}', '{fields[0]['name']}')"
        ]
    return result


@tool()
def field_stats(
    dopnet: str,
    name: str,
    field: str,
    deep: bool = False,
    bins: int = 16,
) -> dict[str, Any]:
    """Value statistics of one field; never returns raw voxels.

    The default (`deep=False`) gives min / max / mean and resolution only. It is cheap
    regardless of voxel count, so it can be called every frame.

    `deep=True` reads the voxels through numpy and adds standard deviation, percentiles,
    a histogram, and counts of NaN/Inf and nonzero voxels. Slow on large fields.

    Vector fields (vel etc.) are MAC-staggered grids whose 3 components have different
    resolutions; statistics are reported per component.

    Args:
        dopnet: DOP network path.
        name: Object name, e.g. smoke_container
        field: Field name, e.g. density, temperature, vel, pressure
        deep: Read all voxels to add the histogram and NaN counts.
        bins: Number of histogram bins when deep=True.
    """
    net = require_dopnet(dopnet)
    obj = require_sim_object(net, name)
    volumes = field_volumes(obj, field)
    if not volumes:
        raise ValueError(
            f"{name}.{field} has no volume prims. "
            f"Check what kind of field it is with list_dop_fields."
        )

    data = obj.findSubData(field)
    components = []
    for index, volume in enumerate(volumes):
        stats = deep_stats(volume, bins) if deep else cheap_stats(volume)
        if len(volumes) > 1:
            stats["component"] = _COMPONENTS[index] if index < 3 else str(index)
        components.append(stats)

    finite = all(part.get("finite", True) for part in components)
    result: dict[str, Any] = {
        "dopnet": net.path(),
        "object": name,
        "field": field,
        "frame": hou.frame(),
        "data_type": data.dataType(),
        "memory_bytes": memory_of(data),
        "deep": deep,
        "finite": finite,
        "components": components if len(components) > 1 else None,
    }
    if len(components) == 1:
        result.update(components[0])
        del result["components"]
    if not finite:
        result["warning"] = (
            f"{name}.{field} has non-finite values (NaN or infinity); the simulation diverged. "
            f"Raise substeps, reduce source strength, or shorten the timestep to satisfy the CFL condition."
        )
    return result
