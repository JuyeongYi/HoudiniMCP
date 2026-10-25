"""Apply filters after a CHOP, with before/after channel statistics.

Creating CHOP networks (chopnet) and CHOP nodes is the job of `create_node` in
`houdini_mcp_base` (`create_node(node_type="chopnet")`; for CHOP nodes `report=True` also
returns a channel summary) - this pack only layers filters on top of that.

It does not stop after applying a filter. It always cooks and returns a channel summary, and
gives the **standard deviation before and after side by side**, so the model does not need to
ask again whether the lag actually took effect.

hou API reference: https://www.sidefx.com/docs/houdini/hom/hou/index.html
"""

from __future__ import annotations

from typing import Any


from houdini_mcp import tool, undoable

from . import _common as c

# Filter name -> (node type, intensity parameter names). Grouped so that one intensity value
# controls it, with details overridden through parms. These are parameter names measured in Houdini 22.0.
FILTERS: dict[str, dict[str, Any]] = {
    "lag": {
        "type": "lag",
        "strength": ("lag1", "lag2"),
        "doc": "Makes the value trail its target. strength is the lag in seconds.",
    },
    "smooth": {
        "type": "filter",
        "strength": ("width",),
        "doc": "Smooths with a moving average. strength is the window width in frames.",
    },
    "limit": {
        "type": "limit",
        "strength": (),
        "doc": "Clamps or quantizes values to min/max. Pass min/max via parms.",
    },
    "shift": {
        "type": "shift",
        "strength": ("scroll",),
        "doc": "Shifts the channel along the time axis. strength is the shift amount.",
    },
    "resample": {
        "type": "resample",
        "strength": ("rate",),
        "doc": "Changes the sample rate. strength is the new rate.",
    },
    "spring": {
        "type": "spring",
        "strength": ("springk",),
        "doc": "Follows with a spring and overshoots. strength is the spring constant.",
    },
    "jiggle": {
        "type": "jiggle",
        "strength": ("stiff",),
        "doc": "Adds secondary oscillation. strength is the stiffness.",
    },
}
FILTER_NAMES = tuple(FILTERS)


@tool()
@undoable("Apply CHOP filter")
def apply_chop_filter(
    path: str,
    filter: str,
    comment: str,
    name: str | None = None,
    strength: float | None = None,
    parms: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Add a filter CHOP after a CHOP and return before/after channel statistics.

    Accepts lag / smooth / limit / shift / resample / spring / jiggle.
    `smooth` is a Filter CHOP (Houdini has no smooth CHOP).

    `strength` maps to a different parameter per filter (units differ too):

        lag        lag1, lag2 (lag in seconds)
        smooth     width (window width, frames)
        limit      none - pass min/max via parms
        shift      scroll (shift amount, frames)
        resample   rate (new sample rate)
        spring     springk (spring constant)
        jiggle     stiff (stiffness)

    For other parameter names use `node_type_info("Chop", <type>)`. The result's
    `settings` are the parameters actually set and `comparison` shows what the
    filter did: smoothing filters lower std; shifting keeps std but changes the
    first value.

    Args:
        path: CHOP to filter.
        filter: One of lag, smooth, limit, shift, resample, spring, jiggle.
        comment: Why this filter is added. Write it in English.
        name: Node name. Houdini picks one if omitted.
        strength: The filter's main parameter (see the table above). Defaults
            to the node default. Passing it for a filter without one (limit)
            raises an error; use parms instead.
        parms: Override detailed parameters directly, e.g. {"min": 0, "max": 1}.
    """
    if filter not in FILTERS:
        lines = "\n".join(
            f"  {key}: {spec['doc']}" for key, spec in FILTERS.items()
        )
        raise ValueError(
            f"filter must be one of {', '.join(FILTER_NAMES)}: {filter!r}\n{lines}"
        )

    source = c.require_chop(path)
    before = {
        track.name(): c.channel_brief(source, track)
        for track in c.cooked_tracks(source)
    }

    spec = FILTERS[filter]
    settings: dict[str, Any] = {}
    if strength is not None:
        if not spec["strength"]:
            raise ValueError(
                f"The {filter} filter has no strength. "
                f"Pass parms directly. {spec['doc']}"
            )
        settings.update({key: strength for key in spec["strength"]})
    if parms:
        settings.update(parms)

    node = c.build(source.parent(), spec["type"], comment, name, settings, [source])
    report = c.node_report(node)

    comparison = []
    for channel in report["channels"]:
        previous = before.get(channel["name"])
        if previous is None or previous.get("std") is None:
            continue
        comparison.append(
            {
                "name": channel["name"],
                "std_before": previous["std"],
                "std_after": channel["std"],
                "std_delta": (channel["std"] or 0.0) - previous["std"],
                "range_before": [previous["min"], previous["max"]],
                "range_after": [channel["min"], channel["max"]],
                "first_before": previous["first"],
                "first_after": channel["first"],
            }
        )
    report["filter"] = filter
    report["source"] = source.path()
    report["settings"] = settings
    report["comparison"] = comparison
    return report
