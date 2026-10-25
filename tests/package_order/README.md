# Measuring the Houdini package load order

To split the MCP server package from the tool packages, "when does which package's
initialization code run" has to be settled. The Houdini documentation specifies only half of this, and the rest
can only be learned by reproducing it directly. This directory measures those rules and pins them down with regression tests.

Measurement environment: Houdini 22.0.368 / Python 3.13 / Windows 11 / Apprentice (2026-09-09)

## Running

```sh
cd tests/package_order
python -m unittest discover -v          # the system python works too
```

It launches hython as a subprocess, so running it with the system python is fine.
If `$HFS` is not set, it looks for the latest version in `C:\Program Files\Side Effects Software`.

Tests that verify by installing into the user's real pref directory (`Documents\houdini22.0\packages`)
have side effects and are disabled by default. To turn them on:

```sh
HMCP_TEST_REAL_PREF=1 python -m unittest test_load_order.RealUserPrefSlotTest
```

Files the tests create are identified by the `zzhmcptest_` prefix and are always cleaned up.

## Rules established by measurement

### 1. Processing order and execution order are opposite

```
Package processing order
  = directory scan order -> (within the same directory) process_order ascending -> otherwise filename alphabetical order
      |  hpath defaults to prepend
HOUDINI_PATH = reverse of the processing order
      |  scripts run in HOUDINI_PATH order
Script execution order = reverse of the processing order
```

A package given `process_order: 1` is processed first, but its `pythonrc.py` runs
last. It is the opposite of intuition, so it is pinned down with a test.

The directory scan order is fixed as follows:

1. `$HOUDINI_USER_PREF_DIR/packages`
2. `$HSITE/houdini<major>.<minor>/packages`
3. `$HOUDINI_PACKAGE_DIR`
4. `$HFS/packages`

`process_order` is valid **only within the same directory**. If packages are scattered across different
slots, order control becomes powerless.

### 2. Whether a hook runs multiple times differs per hook

| Hook | When in several packages | Order |
|---|---|---|
| `python3.13libs/pythonrc.py` | **all run** | HOUDINI_PATH order |
| `python3.13libs/ready.py` | **all run** | HOUDINI_PATH order |
| `python3.13libs/uiready.py` | **all run** | HOUDINI_PATH order |
| `scripts/123.py` | **only the first one** | - |
| `scripts/456.py` | undetermined | runs only when a scene is loaded |

`123.py` must not be used in a package. Only the topmost one on HOUDINI_PATH wins and the rest are
silently ignored, and it even overwrites the user's personal `123.py`.

`456.py` re-runs every time a scene is loaded, so it is unsuitable for server startup.

### 3. The order between stages is guaranteed

`ready.py` starts after `pythonrc.py` has finished in all packages. They do not mix.

### 4. `requires` does not guarantee load order

| Check | Result |
|---|---|
| When the target package is absent | that package is **blocked entirely** (hpath and all hooks) |
| When the target is a package processed later | **order does not change**, and **requires passes** |

That is, `requires` only looks at "whether that JSON file exists". It does not at all guarantee that
the target package was actually loaded or that its `hpath`/`env` were applied. Its nature is completely different from the
`"Plugins": [...]` dependencies of UE plugins.

**Design implication**: an order dependency between the server package and the tool packages cannot be
solved with `requires`. Instead, the order hangs on the stage boundary (`pythonrc` -> `uiready`), and `requires` is used only to
reveal a wrong installation early.

### 5. `requires` notation rules

The notation a tool package uses to point at the server package was pinned down by measurement.

| `requires` value | Result |
|---|---|
| `["houdini_mcp"]` | **passes** - the JSON filename minus the extension |
| `["houdini_mcp.json"]` | blocked - the extension must not be added |
| `["Houdini_MCP"]` | blocked - **it is case-sensitive** |

It is found across directory slots too. It passes even when the tool package is in a slot scanned first (user pref)
and the server package is in a later slot (`HOUDINI_PACKAGE_DIR`). This is because Houdini collects the
whole list of package files first and then judges. So there is no problem if the user installs the server and
tool packs in different locations.

**The JSON filename of the server package is the public interface.** If the name is changed, every tool
package is blocked.

## Pitfall: `HOUDINI_USER_PREF_DIR` and `__HVER__`

`HOUDINI_USER_PREF_DIR` is **ignored entirely** if the value lacks the `__HVER__` token:

```
EnvControl: HOUDINI_USER_PREF_DIR missing __HVER__, ignored.
```

It must be given in the form `.../houdini__HVER__`, and Houdini substitutes it with `houdini22.0`.
If it is ignored, the user's real pref directory is used, so the test isolation silently leaks.

## Pitfall: the shell's `HOME` changes the pref directory

If hython is run from a shell where `HOME` is set, like Git Bash, the pref directory goes astray to
`$HOME/houdini22.0`. The normal Windows path is
`Documents/houdini22.0`.

| Shell | `$HOUDINI_USER_PREF_DIR` |
|---|---|
| PowerShell | `C:/Users/<user>/Documents/houdini22.0` |
| Git Bash (`HOME` set) | `C:/Users/<user>/houdini22.0` |

The harness removes `HOME` from the subprocess environment to eliminate this difference.

## Layout

| File | Role |
|---|---|
| `harness.py` | creates a temporary package tree, runs hython, parses the execution-order log |
| `test_load_order.py` | regression tests for the rules above |

`PackageLab` supports three install slots:

| Slot | Install location | Side effects |
|---|---|---|
| `SLOT_PACKAGE_DIR` | `HOUDINI_PACKAGE_DIR` (scan 3) | none |
| `SLOT_USER_PREF` | packages of the sandbox pref (scan 1) | none |
| `SLOT_USER_PREF_REAL` | the user's real pref packages | yes - opt-in |

It was confirmed that the rules above hold identically in all three slots.

`uiready.py` runs only in interactive sessions, so it cannot be verified with hython.
The result measured with a real GUI session is as follows:

```
HOUDINI_PATH : [zzhmcptest_c, zzhmcptest_b, zzhmcptest_a, zzhmcptest_watchdog]
pythonrc     -> ['C', 'B', 'A']
ready        -> ['C', 'B', 'A']
uiready      -> ['C', 'B', 'A']      # same order as pythonrc
123          -> ['C']                # only one
456          -> (did not run)
```

That is, `uiready.py` is in the same group as `pythonrc`/`ready` - all run, and the order is likewise
the HOUDINI_PATH order. **It can be used as the server startup hook.**

## Unverified items

- Whether `456.py` runs multiple times - when starting with a new scene only `123.py` runs and `456.py`
  does not. It was not triggered by `hou.hipFile.load()` in hython either. It is a hook that re-runs every time a scene is
  loaded and is unsuitable for server startup anyway, so the priority is low.
