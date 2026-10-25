"""Measurement harness for the Houdini package load order.

The Houdini package system has many corners where the execution order cannot be fixed from the documentation alone.
This harness builds a temporary package tree, runs it with a real hython, and records
in which package and in what order each startup hook ran, so the rules are measured.

Caution (pitfalls confirmed by measurement):
  - If hython is run from a shell where HOME is set, such as Git Bash, HOUDINI_USER_PREF_DIR goes astray to
    $HOME/houdiniX.Y. The normal Windows path is Documents/houdiniX.Y.
    So this harness always sets HOUDINI_USER_PREF_DIR explicitly.
  - hpath defaults to prepend, so HOUDINI_PATH is the reverse of the package processing order.
    Script execution order follows the HOUDINI_PATH order, so it is the opposite of the processing order.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

# Hook name -> relative path inside the package directory. {py} is a tag like "3.13".
HOOKS: dict[str, str] = {
    "pythonrc": "python{py}libs/pythonrc.py",
    "ready": "python{py}libs/ready.py",
    "uiready": "python{py}libs/uiready.py",
    "123": "scripts/123.py",
    "456": "scripts/456.py",
}

# Filename prefix of the test packages. A marker so that, when installing into the real user pref directory,
# only what we made is deleted.
PREFIX = "zzhmcptest_"

LOG_ENV = "HMCP_PKGTEST_LOG"

SLOT_PACKAGE_DIR = "package_dir"
"""The slot specified with HOUDINI_PACKAGE_DIR. Directory scan order 3."""

SLOT_USER_PREF = "user_pref"
"""packages inside the temporary directory that HOUDINI_USER_PREF_DIR is redirected to. Scan order 1.

Reproduces the behavior of slot 1 as it is, without touching the real user environment.
"""

SLOT_USER_PREF_REAL = "user_pref_real"
"""The slot that installs into the user's real pref directory (Documents/houdiniX.Y/packages).

Used only when verifying the traditional placement method as it is. It has side effects, so it must be
chosen explicitly, and cleanup is done only for files/directories carrying PREFIX.
"""


class HoudiniNotFound(RuntimeError):
    pass


def find_hfs() -> Path:
    """Find the Houdini install path ($HFS)."""
    env = os.environ.get("HFS")
    if env and Path(env).is_dir():
        return Path(env)

    # Default install locations per platform. If it is not here, the HFS environment variable must say.
    if sys.platform == "win32":
        roots = [Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "Side Effects Software"]
    elif sys.platform == "darwin":
        roots = [Path("/Applications/Houdini"), Path("/Applications")]
    else:
        roots = [Path("/opt"), Path.home() / "houdini"]

    candidates: list[Path] = []
    for root in roots:
        if root.is_dir():
            for pattern in ("Houdini *", "hfs*", "Houdini*"):
                candidates += [p for p in root.glob(pattern) if (p / "bin").is_dir()]
    if not candidates:
        raise HoudiniNotFound("Could not find a Houdini installation. Set the HFS environment variable.")

    def version_key(path: Path) -> tuple[int, ...]:
        nums = re.findall(r"\d+", path.name)
        return tuple(int(n) for n in nums)

    return sorted(candidates, key=version_key)[-1]


def hython_path(hfs: Path) -> Path:
    for name in ("hython.exe", "hython"):
        candidate = hfs / "bin" / name
        if candidate.exists():
            return candidate
    raise HoudiniNotFound(f"Could not find hython: {hfs / 'bin'}")


def houdini_gui_path(hfs: Path) -> Path:
    """The interactive Houdini executable. Needed for verifying uiready.py."""
    for name in ("houdini.exe", "houdini"):
        candidate = hfs / "bin" / name
        if candidate.exists():
            return candidate
    raise HoudiniNotFound(f"Could not find the houdini executable: {hfs / 'bin'}")


def houdini_version(hfs: Path) -> str:
    """Extract major.minor from the install path. Example: "22.0".

    Handles both "Houdini 22.0.368" (Windows) and "hfs22.0.368" (Linux).
    """
    m = re.search(r"(\d+)\.(\d+)", hfs.name)
    if not m:
        raise HoudiniNotFound(f"Could not infer the version: {hfs.name}")
    return f"{m.group(1)}.{m.group(2)}"


def python_tag(hfs: Path) -> str:
    """Derive the Python tag Houdini uses from the install. Example: "3.13"."""
    found = sorted(hfs.glob("houdini/python*libs"))
    for path in found:
        m = re.match(r"python(\d+\.\d+)libs", path.name)
        if m:
            return m.group(1)
    raise HoudiniNotFound(f"Could not find the python*libs directory: {hfs / 'houdini'}")


@dataclass
class Package:
    """One Houdini package for testing."""

    name: str
    process_order: int | None = None
    requires: list[str] = field(default_factory=list)
    recommends: list[str] = field(default_factory=list)
    hooks: tuple[str, ...] = tuple(HOOKS)

    extra_source: dict[str, str] = field(default_factory=dict)
    """Hook name -> extra source to append after the log record. For special packages like the watchdog."""

    @property
    def json_name(self) -> str:
        return f"{PREFIX}{self.name.lower()}.json"

    @property
    def dir_name(self) -> str:
        return f"{PREFIX}{self.name.lower()}"

    def to_json(self, hpath: Path) -> dict:
        # Houdini package JSON uses slash paths regardless of platform.
        doc: dict = {"hpath": hpath.as_posix()}
        if self.process_order is not None:
            doc["process_order"] = self.process_order
        if self.requires:
            doc["requires"] = list(self.requires)
        if self.recommends:
            doc["recommends"] = list(self.recommends)
        return doc


@dataclass
class RunResult:
    """The result of one hython run."""

    events: list[tuple[str, str]]
    """(hook name, package name) in the order they ran."""

    houdini_path: list[str]
    stdout: str
    stderr: str
    returncode: int

    def order_of(self, hook: str) -> list[str]:
        """The package names a given hook ran in, in order."""
        return [pkg for h, pkg in self.events if h == hook]

    def test_packages_on_path(self) -> list[str]:
        """The test packages that came onto HOUDINI_PATH, in order."""
        names = []
        for entry in self.houdini_path:
            base = Path(entry).name
            if base.startswith(PREFIX):
                names.append(base[len(PREFIX):].upper())
        return names


_PROBE = """
import hou
import os
marker = 'HMCP_HPATH:'
for entry in hou.text.expandString('$HOUDINI_PATH').split(os.pathsep):
    print(marker + entry)
"""


class PackageLab:
    """Build a temporary package tree, run it with hython and observe the order.

    Used as a context manager, it cleans up everything it made on exit.
    """

    def __init__(
        self,
        packages: list[Package],
        slot: str = SLOT_PACKAGE_DIR,
        hfs: Path | None = None,
    ) -> None:
        self.packages = packages
        self.slot = slot
        self.hfs = hfs or find_hfs()
        self.hython = hython_path(self.hfs)
        self.py_tag = python_tag(self.hfs)
        self.hou_version = houdini_version(self.hfs)

        self._tmp = Path(tempfile.mkdtemp(prefix="hmcp_pkgtest_"))
        self._installed: list[Path] = []

        self.pkg_root = self._tmp / "pkgs"
        self.log_path = self._tmp / "order.log"
        self.packages_dir = self._resolve_packages_dir()

    # ---- Install location ---------------------------------------------

    @property
    def _sandbox_pref_dir(self) -> Path:
        """The real path of the sandbox pref directory (with __HVER__ substituted)."""
        return self._tmp / f"houdini{self.hou_version}"

    @property
    def _sandbox_pref_template(self) -> Path:
        """The value to put in HOUDINI_USER_PREF_DIR.

        If this value lacks the __HVER__ token, Houdini prints
        "EnvControl: HOUDINI_USER_PREF_DIR missing __HVER__, ignored." and ignores
        it entirely. Then the user's real pref directory is used and the isolation leaks.
        """
        return self._tmp / "houdini__HVER__"

    def _resolve_packages_dir(self) -> Path:
        if self.slot == SLOT_PACKAGE_DIR:
            return self._tmp / "packages"
        if self.slot == SLOT_USER_PREF:
            return self._sandbox_pref_dir / "packages"
        if self.slot == SLOT_USER_PREF_REAL:
            return real_user_pref_dir(self.hfs) / "packages"
        raise ValueError(f"Unknown slot: {self.slot}")

    # ---- Context ------------------------------------------------------

    def __enter__(self) -> "PackageLab":
        self.build()
        return self

    def __exit__(self, *_exc) -> None:
        self.cleanup()

    def build(self) -> None:
        self.packages_dir.mkdir(parents=True, exist_ok=True)
        for pkg in self.packages:
            pkg_dir = self.pkg_root / pkg.dir_name
            for hook in pkg.hooks:
                rel = HOOKS[hook].format(py=self.py_tag)
                target = pkg_dir / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                source = _hook_source(hook, pkg.name) + pkg.extra_source.get(hook, "")
                target.write_text(source, encoding="utf-8")

            json_path = self.packages_dir / pkg.json_name
            json_path.write_text(
                json.dumps(pkg.to_json(pkg_dir), indent=2), encoding="utf-8"
            )
            self._installed.append(json_path)

    def cleanup(self) -> None:
        # When installed in the real user pref, delete only the files we made.
        for path in self._installed:
            if path.name.startswith(PREFIX) and path.exists():
                path.unlink()
        self._installed.clear()
        shutil.rmtree(self._tmp, ignore_errors=True)

    # ---- Running ------------------------------------------------------

    def env(self) -> dict[str, str]:
        env = dict(os.environ)
        env["HFS"] = str(self.hfs)
        env[LOG_ENV] = str(self.log_path)

        # Keeps the pref directory from going astray in shells where HOME is set (Git Bash etc.).
        env.pop("HOME", None)

        if self.slot == SLOT_PACKAGE_DIR:
            env["HOUDINI_PACKAGE_DIR"] = str(self.packages_dir)
            # The pref directory must also be redirected to the sandbox so the user's real packages do not get mixed in.
            env["HOUDINI_USER_PREF_DIR"] = str(self._sandbox_pref_template)
        elif self.slot == SLOT_USER_PREF:
            env.pop("HOUDINI_PACKAGE_DIR", None)
            env["HOUDINI_USER_PREF_DIR"] = str(self._sandbox_pref_template)
        elif self.slot == SLOT_USER_PREF_REAL:
            env.pop("HOUDINI_PACKAGE_DIR", None)
            env.pop("HOUDINI_USER_PREF_DIR", None)
        return env

    def run(
        self, snippet: str = "", env_extra: dict[str, str] | None = None
    ) -> RunResult:
        """Run once with hython.

        env_extra is laid over the environment variables the slot decides. Used when making packages
        installed in different slots load together in one session.
        """
        if self.log_path.exists():
            self.log_path.unlink()

        env = self.env()
        if env_extra:
            env.update(env_extra)

        proc = subprocess.run(
            [str(self.hython), "-c", _PROBE + snippet],
            env=env,
            capture_output=True,
            text=True,
            timeout=300,
        )

        events: list[tuple[str, str]] = []
        if self.log_path.exists():
            for line in self.log_path.read_text(encoding="utf-8").splitlines():
                if "|" in line:
                    hook, _, pkg = line.partition("|")
                    events.append((hook.strip(), pkg.strip()))

        houdini_path = [
            line[len("HMCP_HPATH:"):]
            for line in proc.stdout.splitlines()
            if line.startswith("HMCP_HPATH:")
        ]

        return RunResult(
            events=events,
            houdini_path=houdini_path,
            stdout=proc.stdout,
            stderr=proc.stderr,
            returncode=proc.returncode,
        )

    def run_gui(self, timeout: int = 600) -> RunResult:
        """Run with a real GUI session (houdini.exe).

        uiready.py runs only in interactive sessions, so it cannot be verified with hython.
        Exit is handled by the watchdog package, so make_gui_watchdog() must be
        included in the packages list. Without it, the Houdini window stays
        open until the timeout.
        """
        if self.log_path.exists():
            self.log_path.unlink()

        env = self.env()
        env["HOUDINI_NO_SPLASH"] = "1"

        proc = subprocess.run(
            [str(houdini_gui_path(self.hfs))],
            env=env,
            capture_output=True,
            text=True,
            timeout=timeout,
        )

        events: list[tuple[str, str]] = []
        houdini_path: list[str] = []
        if self.log_path.exists():
            for line in self.log_path.read_text(encoding="utf-8").splitlines():
                if "|" not in line:
                    continue
                hook, _, value = line.partition("|")
                hook, value = hook.strip(), value.strip()
                if hook == "hpath":
                    houdini_path.append(value)
                else:
                    events.append((hook, value))

        return RunResult(
            events=events,
            houdini_path=houdini_path,
            stdout=proc.stdout,
            stderr=proc.stderr,
            returncode=proc.returncode,
        )


def real_user_pref_dir(hfs: Path | None = None) -> Path:
    """Ask Houdini directly for the user's real HOUDINI_USER_PREF_DIR.

    It must be asked in an environment with HOME removed to get the normal Windows path (Documents/houdiniX.Y).
    If the shell sets HOME, it goes astray to $HOME/houdiniX.Y.
    """
    hfs = hfs or find_hfs()
    env = dict(os.environ)
    env.pop("HOME", None)
    env.pop("HOUDINI_USER_PREF_DIR", None)
    proc = subprocess.run(
        [
            str(hython_path(hfs)),
            "-c",
            "import hou; print('HMCP_PREF:' + hou.text.expandString('$HOUDINI_USER_PREF_DIR'))",
        ],
        env=env,
        capture_output=True,
        text=True,
        timeout=300,
    )
    for line in proc.stdout.splitlines():
        if line.startswith("HMCP_PREF:"):
            return Path(line[len("HMCP_PREF:"):].strip())
    raise HoudiniNotFound(f"Could not get HOUDINI_USER_PREF_DIR.\n{proc.stderr}")


def make_gui_watchdog(quit_after_waits: int = 20) -> Package:
    """A watchdog package that auto-exits the GUI session and records HOUDINI_PATH.

    process_order is given a very small value so it is 'processed' first, and as a result
    it sits last in HOUDINI_PATH so uiready.py runs 'last'.
    So the exit is scheduled after the uiready of all other packages has finished.

    The exit happens after the UI event loop has turned a few times, so the window never
    closes before the uiready stage finishes.
    """
    source = (
        "import os\n"
        "import hou\n"
        "import hdefereval\n"
        f"with open(os.environ[{LOG_ENV!r}], 'a') as _f:\n"
        "    for _entry in hou.text.expandString('$HOUDINI_PATH').split(os.pathsep):\n"
        "        print('hpath | ' + _entry, file=_f)\n"
        "def _quit():\n"
        "    hou.exit(suppress_save_prompt=True)\n"
        f"hdefereval.executeDeferredAfterWaiting(_quit, {quit_after_waits})\n"
    )
    return Package(
        "WATCHDOG",
        process_order=-10_000,
        hooks=("uiready",),
        extra_source={"uiready": source},
    )


def _hook_source(hook: str, package_name: str) -> str:
    """The hook script body. Uses print to avoid backslash escapes."""
    payload = f"{hook} | {package_name}"
    return (
        "import os\n"
        f"with open(os.environ[{LOG_ENV!r}], 'a') as _f:\n"
        f"    print({payload!r}, file=_f)\n"
    )
