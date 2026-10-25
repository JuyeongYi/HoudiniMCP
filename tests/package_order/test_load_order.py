"""A regression test that pins down the Houdini package load-order rules by measurement.

The rules fixed here are the premise of the MCP server/tool package split design. If these rules change
as the Houdini version goes up, the design silently breaks, so they are pinned down by tests.

How to run:
    hython -m unittest discover tests/package_order
    or with the system python too (because it launches hython as a subprocess).

Tests that use the user's real pref directory (Documents/houdiniX.Y/packages) are
skipped by default. To turn them on:
    HMCP_TEST_REAL_PREF=1
"""

from __future__ import annotations

import os
import unittest
from pathlib import Path

from harness import (
    SLOT_PACKAGE_DIR,
    SLOT_USER_PREF,
    SLOT_USER_PREF_REAL,
    Package,
    PackageLab,
    make_gui_watchdog,
    real_user_pref_dir,
)

REAL_PREF_ENABLED = os.environ.get("HMCP_TEST_REAL_PREF") == "1"


class LoadOrderTest(unittest.TestCase):
    """Default rules in scan-order slot 3 (HOUDINI_PACKAGE_DIR)."""

    slot = SLOT_PACKAGE_DIR

    def lab(self, packages: list[Package]) -> PackageLab:
        return PackageLab(packages, slot=self.slot)

    def test_alphabetical_processing_reverses_execution(self) -> None:
        """Processed in filename alphabetical order, and the execution order is the reverse of that.

        Because hpath defaults to prepend, HOUDINI_PATH becomes the reverse of the processing order,
        and scripts run in HOUDINI_PATH order.
        """
        packages = [Package("A"), Package("B"), Package("C")]
        with self.lab(packages) as lab:
            result = lab.run()

        self.assertEqual(result.test_packages_on_path(), ["C", "B", "A"])
        self.assertEqual(result.order_of("pythonrc"), ["C", "B", "A"])
        self.assertEqual(result.order_of("ready"), ["C", "B", "A"])

    def test_process_order_controls_execution_order(self) -> None:
        """process_order can override the alphabetical order.

        The smaller process_order is, the earlier it is 'processed', and so the script runs
        'last'. It is the opposite of intuition, so it is pinned down with a test.
        """
        packages = [
            Package("A", process_order=3),
            Package("B", process_order=2),
            Package("C", process_order=1),
        ]
        with self.lab(packages) as lab:
            result = lab.run()

        self.assertEqual(result.order_of("pythonrc"), ["A", "B", "C"])
        self.assertEqual(result.order_of("ready"), ["A", "B", "C"])

    def test_stages_do_not_interleave(self) -> None:
        """The order between stages is guaranteed: ready starts after all pythonrc have finished."""
        packages = [Package("A"), Package("B"), Package("C")]
        with self.lab(packages) as lab:
            result = lab.run()

        stages = [hook for hook, _ in result.events]
        first_ready = stages.index("ready")
        self.assertNotIn("pythonrc", stages[first_ready:])

    def test_123_runs_only_once_across_packages(self) -> None:
        """123.py runs for only the top one on HOUDINI_PATH.

        Unlike pythonrc/ready it is not 'run all'. So if a package initializes
        with 123.py, it silently overwrites other packages (and the user's personal 123.py).
        """
        packages = [Package("A"), Package("B"), Package("C")]
        with self.lab(packages) as lab:
            result = lab.run()

        self.assertEqual(result.order_of("123"), ["C"])

    def test_requires_blocks_package_when_target_missing(self) -> None:
        """If the requires target is absent, that package is not processed at all."""
        packages = [
            Package("A", requires=["no_such_package"]),
            Package("B"),
        ]
        with self.lab(packages) as lab:
            result = lab.run()

        self.assertNotIn("A", result.test_packages_on_path())
        self.assertEqual(result.order_of("pythonrc"), ["B"])

    def test_requires_does_not_reorder_processing(self) -> None:
        """requires is only an existence check and does not change the load order.

        Even if B requires C, the processing order stays alphabetical. More important is that
        B's requires passes even at a time when C has not been processed yet.
        That is, requires does not at all guarantee that 'the target is already loaded'.
        """
        packages = [
            Package("A"),
            Package("B", requires=[f"{Package('C').json_name[:-len('.json')]}"]),
            Package("C"),
        ]
        with self.lab(packages) as lab:
            result = lab.run()

        # B was not blocked (requires passed).
        self.assertIn("B", result.test_packages_on_path())
        # And the order stays alphabetical = execution is the reverse of that.
        self.assertEqual(result.order_of("pythonrc"), ["C", "B", "A"])


class UserPrefSlotTest(LoadOrderTest):
    """Whether the same rules hold in scan-order slot 1 (HOUDINI_USER_PREF_DIR/packages).

    HOUDINI_USER_PREF_DIR is redirected to a temporary directory to reproduce
    slot 1 without touching the user's environment. It is the same path shape as the traditional package placement.
    """

    slot = SLOT_USER_PREF


@unittest.skipUnless(
    REAL_PREF_ENABLED,
    "Disabled by default because it touches the real pref directory. Enable with HMCP_TEST_REAL_PREF=1.",
)
class RealUserPrefSlotTest(LoadOrderTest):
    """Verify by installing into the user's real Documents/houdiniX.Y/packages.

    Closest to reality but has side effects. Files the test made are identified by PREFIX and
    always cleaned up.
    """

    slot = SLOT_USER_PREF_REAL

    def test_pref_dir_is_not_home_based(self) -> None:
        """Check that the pref directory lands on the Documents side, not on $HOME.

        If hython is run from a shell where HOME is set, like Git Bash, it goes astray to $HOME/houdiniX.Y.
        That is why the harness removes HOME.
        """
        pref = real_user_pref_dir()
        self.assertTrue(pref.is_dir(), f"The pref directory does not exist: {pref}")
        self.assertNotEqual(
            pref,
            Path.home() / pref.name,
            "The pref directory was resolved relative to HOME.",
        )


class RequiresSpellingTest(unittest.TestCase):
    """Pin down how to write the requires target.

    Tool packages point at the server package with requires, so this notation rule becomes
    the public interface.
    """

    def _tools_loaded(self, requires: list[str] | None) -> bool:
        server = Package("SERVER")
        tools = Package("TOOLS", requires=requires or [])
        with PackageLab([server, tools]) as lab:
            result = lab.run()
        return "TOOLS" in result.test_packages_on_path()

    def test_bare_name_without_extension_passes(self) -> None:
        # The name of Package("SERVER")'s JSON filename minus ".json".
        name = Package("SERVER").json_name[: -len(".json")]
        self.assertTrue(self._tools_loaded([name]))

    def test_name_with_json_extension_is_rejected(self) -> None:
        self.assertFalse(self._tools_loaded([Package("SERVER").json_name]))

    def test_name_is_case_sensitive(self) -> None:
        name = Package("SERVER").json_name[: -len(".json")]
        self.assertFalse(self._tools_loaded([name.upper()]))


class RequiresAcrossSlotsTest(unittest.TestCase):
    """Whether requires holds even when the server and tool packages are in different directory slots.

    If the tool is in a slot scanned first and the server in a later slot, then at the time the tool is
    judged the server has not been scanned yet. It must still pass so the user can
    choose the install location freely.
    """

    def test_requires_finds_package_in_a_later_scanned_slot(self) -> None:
        server = Package("SERVER")
        tools = Package(
            "TOOLS", requires=[Package("SERVER").json_name[: -len(".json")]]
        )

        # The server in HOUDINI_PACKAGE_DIR (scan 3), the tool in user pref (scan 1).
        server_lab = PackageLab([server], slot=SLOT_PACKAGE_DIR)
        tools_lab = PackageLab([tools], slot=SLOT_USER_PREF)
        server_lab.build()
        tools_lab.build()
        try:
            env_extra = {"HOUDINI_PACKAGE_DIR": str(server_lab.packages_dir)}
            result = tools_lab.run(env_extra=env_extra)
        finally:
            tools_lab.cleanup()
            server_lab.cleanup()

        self.assertIn("TOOLS", result.test_packages_on_path())
        self.assertIn("SERVER", result.test_packages_on_path())


@unittest.skipUnless(
    os.environ.get("HMCP_TEST_GUI") == "1",
    "Disabled by default because it really launches the Houdini GUI. Enable with HMCP_TEST_GUI=1.",
)
class GuiHookTest(unittest.TestCase):
    """uiready.py runs only in interactive sessions, so it can be verified only with the GUI."""

    def test_uiready_runs_for_every_package_in_path_order(self) -> None:
        packages = [Package("A"), Package("B"), Package("C"), make_gui_watchdog()]
        with PackageLab(packages) as lab:
            result = lab.run_gui()

        uiready = [pkg for pkg in result.order_of("uiready") if pkg != "WATCHDOG"]

        # Same group as pythonrc/ready: all run and the order is the same.
        self.assertEqual(uiready, ["C", "B", "A"])
        self.assertEqual(uiready, result.order_of("pythonrc"))

    def test_123_still_runs_only_once_in_gui(self) -> None:
        packages = [Package("A"), Package("B"), Package("C"), make_gui_watchdog()]
        with PackageLab(packages) as lab:
            result = lab.run_gui()

        self.assertEqual(result.order_of("123"), ["C"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
