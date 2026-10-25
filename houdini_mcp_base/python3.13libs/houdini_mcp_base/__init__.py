"""Foundation tools used in every context: scene and node inspection, node creation and wiring, parameters, errors, geometry stats, viewport, ROPs and scripting.

Holds what is used whatever you do in whatever context. Split into modules only.

    info       Scene/node/graph queries - ports, direct connections and indirect references as one graph
    edit       Node creation/manipulation/connection/flags/locks, regardless of network type
    annotate   Make the graph human-readable - node color/shape/position, network boxes, sticky notes
    build      Create many nodes at once, atomically, down to parameters and connections
    parms      Parameter queries - name/label search, instance menus, ramp values
    parmedit   Edit the parameters themselves - spare, link, lock, revert, button, ramp
    presets    Find and apply node parameter presets
    transform  Node transforms and OBJ hierarchy - separate world/parm/local/pre views
    context    Dependencies of one node - not just direct connections but indirect references, both directions
    explain    Comprehensive explanation of one node - what used to take five calls, in one
    analyze    Sweep the whole network - summary, cook order, expensive nodes, snapshot compare
    geometry   Geometry counts/attributes/groups - frame can be specified
    geostats   Distribution stats, group members, prim intrinsics, trends over time
    cache      Disk cache - write, check whether it is up to date, delete
    rop        Run ROPs - bake regardless of type and check the result files. Long jobs go to the background
    jobs       Background job status/cancel - seen through job files whichever pack started them
    viewport   Viewport capture/view/display options - check the result you built by eye
    video      Bake frames to video and make A/B comparison videos - external ffmpeg at FFMPEG_BIN_PATH
    volumes    Read volume fields by position and compare two fields - SOP volumes/VDB and COP layers
    measure    Measure anything with a VEX snippet and get stats - does not change the scene (parameters are changed briefly and restored)
    visualize  Attribute visualizers - see how values are distributed as color
    nodetypes  Node type catalog and help - see first what can be created
    scene      Scene file save/open, frame range
    deps       Scene file references - list, portability verdict, collect, path substitution
    takes      Takes - keep parameter variations apart and switch between them
    diagnose   Error/warning queries and cooks, cleaning up unused nodes
    anim       Parameter expressions and keyframes
    history    Undo / Redo and cook update mode
    execute    The escape hatch for what tools cannot do. The last resort

Modules without tools are not put in TOOL_MODULES.

    _common       Helpers the base modules share (node lookup, traversal, candidate suggestions, geometry, type info, box/note reading)
    _nodeops      Node creation/connection/reporting helpers - shared by edit (create_node etc.) and build (create_network)
    _stats        Distribution stats (min/max/quantiles/histogram) - shared by geostats and measure
    _vexrun       Attribute VOP verb that runs a VEX snippet without a node - shared by volumes and measure
    _ports        Node input/output ports (name/label/data type/connections), name->index, VOP/COP type checks
    parmset       Engine that sets values on parameters (menu validation, vectors, candidates, warnings)
    helpdocs      Node help and Tab menu index from $HFS/houdini/help/nodes.zip
    parmtemplate  Shared helpers that build hou.ParmTemplate
    paths         Path expansion, raw text preservation, sequences, $HFS
    ffmpeg        Find/run external ffmpeg, encoder selection, drawtext, ffprobe verification

Other tool packs do not import this pack (packs are independent of each other). If a helper
such as paths, rop or parmtemplate is needed, copy it into your own pack.

Modules are not imported here. register_pack reads TOOL_MODULES and reads them one by one
in isolation, so even if one module is broken the remaining tools are registered.
"""

TOOL_MODULES = (
    "info",
    "edit",
    "annotate",
    "build",
    "parms",
    "parmedit",
    "presets",
    "transform",
    "context",
    "explain",
    "analyze",
    "geometry",
    "geostats",
    "volumes",
    "measure",
    "cache",
    "rop",
    "jobs",
    "viewport",
    "video",
    "visualize",
    "nodetypes",
    "scene",
    "deps",
    "takes",
    "diagnose",
    "anim",
    "history",
    "execute",
)
