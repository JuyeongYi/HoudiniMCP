"""HDA authoring and management tools: bake subnets into digital assets, build
their interface, install them and keep them under version control.

    create      subnet → HDA, copy the definition
    interface   parameter interface of the HDA **definition** — add, promote, modify, delete, reorder
    edit_loop   contents editing loop — wrap into a subnet, unlock, bake back into the definition
    sections    sections inside the definition — callback scripts such as PythonModule, OnCreated
    manage      install, uninstall, reload, query, Tab menu/input count options
    vcs         expand into a Git-friendly directory and collapse it back
    check       validate by actually placing an instance and cooking it (including input wiring)

The boundary differs from parmedit of `houdini_mcp_base`. That one attaches spare parameters to **a single
node instance** (they stay on that node only). This one fixes the interface of the **HDA definition**
(all instances of that type change together and it is saved in the .hda file).

Building parameter templates is done by this pack's `parmtemplate` helper (copied from base -
packs do not import each other).
DialogScript strings are never assembled by hand.

Modules are not imported here. register_pack reads TOOL_MODULES and loads them one by one
in isolation, so even if one module breaks the other tools still register.
"""

TOOL_MODULES = (
    "create",
    "interface",
    "edit_loop",
    "sections",
    "manage",
    "vcs",
    "check",
)
