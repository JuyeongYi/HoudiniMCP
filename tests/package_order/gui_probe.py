"""Measure with a real GUI session whether uiready.py runs multiple times and in what order.

uiready.py runs only in interactive sessions, so it cannot be verified with hython.
This script really opens a Houdini window and then closes it automatically (the watchdog package
schedules hou.exit). One run takes 1~2 minutes.

    python gui_probe.py
"""

from __future__ import annotations

import sys
from pathlib import Path

from harness import Package, PackageLab, make_gui_watchdog


def main() -> int:
    packages = [
        Package("A"),
        Package("B"),
        Package("C"),
        make_gui_watchdog(),
    ]

    print("Launching the Houdini GUI. Wait until the window closes by itself...")
    with PackageLab(packages) as lab:
        result = lab.run_gui()

    on_path = [
        Path(entry).name for entry in result.houdini_path if "zzhmcptest_" in entry
    ]

    print(f"\nreturncode: {result.returncode}")
    print(f"Test packages on HOUDINI_PATH: {on_path}")

    print("\nExecution order per hook:")
    for hook in ("pythonrc", "ready", "uiready", "123", "456"):
        order = result.order_of(hook)
        print(f"  {hook:9s} -> {order if order else '(did not run)'}")

    uiready = [pkg for pkg in result.order_of("uiready") if pkg != "WATCHDOG"]
    print("\nVerdict:")
    if len(uiready) == 3:
        print(f"  uiready.py ran in every package. Order: {uiready}")
        if uiready == result.order_of("pythonrc"):
            print("  The order is the same as pythonrc = it follows the HOUDINI_PATH order.")
        else:
            print(f"  Note: differs from the pythonrc order ({result.order_of('pythonrc')}).")
    elif len(uiready) == 1:
        print(f"  uiready.py ran in only one ({uiready}). Same way as 123.py.")
    elif not uiready:
        print("  uiready.py did not run at all. The GUI may have failed to start.")
        if result.stderr:
            print(f"\nstderr:\n{result.stderr[:2000]}")
        return 1
    else:
        print(f"  Unexpected result: {uiready}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
