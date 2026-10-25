"""TOP (PDG) tools: cook TOP networks (foreground, session-async or background hython), count work items by state, inspect why work items failed, and list schedulers. Building TOP networks is done with the base create_node / connect_nodes / set_parms.

    cook       cook_top (generate/cook/dirty/cancel, foreground / session async / background),
               top_status (work item counts per state, scheduler, node errors)
    workitems  failed_work_items (failed items grouped by the same cause, with log tails),
               work_item_info (attributes, output files, command, log)
    scheduler  list_schedulers (scheduler type, slots, number of jobs running now)

Building TOP networks is done by base's create_node / connect_nodes / set_parms.
This pack only handles what exists only in PDG - cooking and work items.

`_pdg` and `_jobs` are helpers, not tools. `_pdg` does not import houdini_mcp, so the
background hython process summarizes results with the same code.

Modules are not imported here. register_pack reads TOOL_MODULES and loads them one by one
in isolation, so even if one module is broken the remaining tools are still registered.
"""

TOOL_MODULES = ("cook", "workitems", "scheduler")
