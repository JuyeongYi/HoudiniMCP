"""Translate a VEXpression (`@P.y += 1;`) into plain VEX that vcc can compile.

What goes into a wrangle is not VEX but **VEXpression**. This is not an invented name:
the label of the wrangle's `snippet` parameter is literally `VEXpression` inside Houdini
(measured - all three of attribwrangle / volumewrangle / pointwrangle).

The difference between the two is why this module exists. VEX has no `@`, and vcc accepts only VEX.
`@name` is sugar that the Snippet VOP turns into a bound parameter when it wraps the snippet in a
CVEX function. We do exactly the same conversion here - `@` is not wrong, it is just on a different
layer, so bringing it down one layer lets vcc read it.

We cannot have Houdini do that conversion. attribvop1 inside attribwrangle has
canGenerateCookCode() False, so the generated code cannot be pulled out.

## How line and column numbers are preserved

Two devices are used.

1. `#line 1 "vex"` is planted right before the function body. Then the line numbers of vcc
   diagnostics come out relative to the code the user gave. It does not matter how many lines the wrapper has.
2. When removing `@`, **the length is preserved.** `v@scale` becomes `  scale` - the prefix and
   the `@` slot are filled with spaces, so even column numbers do not drift.

## Type inference

These are rules confirmed by measuring Houdini (22.0.368). Even if the input geometry already has an
attribute of that name, **the type is not taken from there.** Without a prefix, look at the table
below, and if it is not in the table it is float. We must do exactly the same so that the same
diagnostics as Houdini come out.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from collections.abc import Mapping
from typing import Any

PREFIX_TYPES: dict[str, str] = {
    "f": "float",
    "i": "int",
    "v": "vector",
    "p": "vector4",
    "u": "vector2",
    "2": "matrix2",
    "3": "matrix3",
    "4": "matrix",
    "s": "string",
    "d": "dict",
}
"""Prefix before `@` -> VEX type. Sizes confirmed by measurement: u=2, v=3, p=4, 2=4, 3=9, 4=16."""

IMPLICIT_TYPES: dict[str, str] = {
    # vector - measured
    "P": "vector",
    "N": "vector",
    "Cd": "vector",
    "v": "vector",
    "up": "vector",
    "force": "vector",
    "torque": "vector",
    "center": "vector",
    "rest": "vector",
    "uv": "vector",
    "scale": "vector",
    "accel": "vector",
    # vector4 - measured
    "orient": "vector4",
    "rot": "vector4",
    "backtrack": "vector4",
    # int - measured. Some are wrangle globals rather than attributes.
    "id": "int",
    "nextid": "int",
    "pstate": "int",
    "ptnum": "int",
    "numpt": "int",
    "primnum": "int",
    "numprim": "int",
    "vtxnum": "int",
    "numvtx": "int",
    "elemnum": "int",
    "numelem": "int",
    "ix": "int",
    "iy": "int",
    "iz": "int",
    "resx": "int",
    "resy": "int",
    "resz": "int",
    # string - measured
    "name": "string",
    "instance": "string",
}
"""Type of `@name` without a prefix. If not here, it is float (Houdini does the same)."""

GROUP_PREFIX = "group_"
"""`@group_foo` is group membership, so it is int."""

WRANGLE_GLOBALS: frozenset[str] = frozenset(
    {
        "ptnum",
        "numpt",
        "primnum",
        "numprim",
        "vtxnum",
        "numvtx",
        "elemnum",
        "numelem",
        "Time",
        "Frame",
        "TimeInc",
        "SimTime",
        "SimFrame",
        "ix",
        "iy",
        "iz",
        "resx",
        "resy",
        "resz",
    }
)
"""Globals a wrangle always supplies, rather than attributes.

These are names that must not trigger a warning that they are missing from the input geometry. `group_*` and
`opinput*` are exceptions for the same reason, but are filtered separately by the prefix rule.
"""

DEFAULTS: dict[str, str] = {
    "float": "0",
    "int": "0",
    "vector": "{0, 0, 0}",
    "vector2": "{0, 0}",
    "vector4": "{0, 0, 0, 0}",
    "matrix2": "1",
    "matrix3": "1",
    "matrix": "1",
    "string": '""',
    "dict": "{}",
}
"""Default values of the binding parameters. All were confirmed to actually compile."""

CHANNEL_TYPES: dict[str, str] = {
    "ch": "float",
    "chf": "float",
    "chi": "int",
    "chv": "vector",
    "chu": "vector2",
    "chp": "vector4",
    "ch2": "matrix2",
    "ch3": "matrix3",
    "ch4": "matrix",
    "chs": "string",
    "chsop": "string",
    "chdict": "dict",
    "chramp": "float",
    "chrampderiv": "float",
}
"""Spare parameter type to derive from calls like `chf("scale")`. `chsop` is a string that takes a node
path (create_channel_parms makes it a reference parameter)."""

CHECK_FUNCTION = "houdini_mcp_vex_check"
"""Name of the wrapper function for validation. It does not remain in the scene, so any name will do."""

_BINDING = re.compile(
    r"(?P<prefix>[fivpu234sd])?(?P<array>\[\])?@(?P<name>[A-Za-z_][A-Za-z_0-9]*)"
)

_ACCESS = re.compile(r"(?:\s*\.\s*[A-Za-z_][A-Za-z_0-9]*|\s*\[[^\]]*\])*")
"""Component/index access following a binding. Used to skip over `@P.y`, `@arr[3]`."""

_ASSIGN = re.compile(r"\s*(?P<op>\+\+|--|(?:\+|-|\*|/|%|&|\||\^|<<|>>)?=)(?!=)")
"""Operators counted as writes. `==`, `!=`, `<=`, `>=` do not match."""

_CHANNEL = re.compile(
    r"\b(?P<fn>ch[a-z0-9]*)\s*\(\s*(?P<quote>[\"'])(?P<name>[^\"']*)(?P=quote)"
)

_VECTOR_CAST = re.compile(r"\bvector\s*\(\s*$")
"""`vector(chramp("c", ...))` - a ramp result taken as a vector is a color ramp (same rule as the Houdini button)."""

_INCLUDE = re.compile(r"^\s*#\s*include\b")


def anchor(code: str, label: str) -> str:
    """Plant `#line` anchors in the code to pin diagnostic line numbers to the original.

    Each time the preprocessor passes one `#include`, it shifts the line number by one
    (measured: with two includes, two lines are shifted). So a `#line` is planted again right
    after the include line to restore the number. `#line` re-establishes the number regardless
    of the physical line count, so even if lines are inserted, the user code's numbers stay the same.
    """
    masked = mask(code)
    out = [f'#line 1 "{label}"']
    for number, (line, masked_line) in enumerate(
        zip(code.splitlines(), masked.splitlines()), start=1
    ):
        out.append(line)
        if _INCLUDE.match(masked_line):
            out.append(f'#line {number + 1} "{label}"')
    return "\n".join(out)


@dataclass
class Binding:
    """One attribute the snippet references."""

    name: str
    base_type: str
    array: bool = False
    explicit: bool = False
    read: bool = False
    write: bool = False
    lines: list[int] = field(default_factory=list)

    @property
    def vex_type(self) -> str:
        return f"{self.base_type}[]" if self.array else self.base_type

    def declaration(self) -> str:
        """One cvex parameter declaration line. Even if only read, it is kept as export.

        Houdini also opens wrangle bindings for both reading and writing. Without export,
        `@P.y += 1` is wrongly flagged as 'Read-only expression'.
        """
        if self.array:
            return f"export {self.base_type} {self.name}[] = {{}}"
        return f"export {self.base_type} {self.name} = {DEFAULTS[self.base_type]}"

    def to_dict(self) -> dict[str, Any]:
        access = "".join(("r" if self.read else "", "w" if self.write else "")) or "?"
        return {
            "name": self.name,
            "type": self.vex_type,
            "access": access,
            "explicit_type": self.explicit,
            "lines": self.lines,
        }


def mask(code: str, *, strings: bool = True) -> str:
    """A copy with comments (and optionally strings) covered by spaces. The line structure is kept.

    This is so that `@` inside a comment like `// fix @Cd` or a string like `"@P"` is not mistaken
    for an attribute. Length and newlines are preserved, so positions are 1:1 with the original.
    """
    out = list(code)
    index = 0
    size = len(code)
    while index < size:
        char = code[index]
        following = code[index + 1] if index + 1 < size else ""

        if char == "/" and following == "/":
            while index < size and code[index] != "\n":
                out[index] = " "
                index += 1
        elif char == "/" and following == "*":
            out[index] = out[index + 1] = " "
            index += 2
            while index < size:
                if code[index] == "*" and index + 1 < size and code[index + 1] == "/":
                    out[index] = out[index + 1] = " "
                    index += 2
                    break
                if code[index] != "\n":
                    out[index] = " "
                index += 1
        elif strings and char in "\"'":
            quote = char
            out[index] = " "
            index += 1
            while index < size and code[index] != quote:
                if code[index] == "\\" and index + 1 < size:
                    out[index] = " "
                    if code[index + 1] != "\n":
                        out[index + 1] = " "
                    index += 2
                    continue
                if code[index] != "\n":
                    out[index] = " "
                index += 1
            if index < size:
                out[index] = " "
                index += 1
        else:
            index += 1
    return "".join(out)


def _line_of(code: str, offset: int) -> int:
    return code.count("\n", 0, offset) + 1


def _resolve_type(name: str, prefix: str, overrides: Mapping[str, str] | None) -> str:
    if prefix:
        return PREFIX_TYPES[prefix]
    if overrides and name in overrides:
        return overrides[name]
    if name.startswith(GROUP_PREFIX):
        return "int"
    return IMPLICIT_TYPES.get(name, "float")


def translate(
    code: str, *, attrib_types: Mapping[str, str] | None = None
) -> tuple[str, list[Binding], list[dict[str, Any]]]:
    """Convert a snippet to a plain VEX body. (body, bindings, conflicts).

    The body has **the same number of characters** as the original, because the prefix and `@` are
    filled with spaces, as in `v@scale` -> `  scale`. Not a single line or column drifts.

    Args:
        code: The wrangle snippet.
        attrib_types: Specify directly the type of attributes without a prefix.
            Give it as `{"myvec": "vector"}`. Used when the model did not use a prefix in the
            snippet but knows the attribute is not float.
    """
    if attrib_types:
        unknown = sorted(set(attrib_types.values()) - set(DEFAULTS))
        if unknown:
            raise ValueError(
                f"Unknown VEX type: {', '.join(unknown)}. "
                f"Available: {', '.join(sorted(DEFAULTS))}"
            )

    masked = mask(code)
    body = list(code)
    bindings: dict[str, Binding] = {}
    conflicts: list[dict[str, Any]] = []

    for match in _BINDING.finditer(masked):
        prefix = match.group("prefix") or ""
        array = bool(match.group("array"))
        name = match.group("name")
        line = _line_of(code, match.start())
        base_type = _resolve_type(name, prefix, attrib_types)

        # Replace the prefix and `@` with spaces. The length must be the same to preserve column numbers.
        for position in range(match.start(), match.start("name")):
            body[position] = " "

        existing = bindings.get(name)
        if existing is None:
            bindings[name] = Binding(
                name=name,
                base_type=base_type,
                array=array,
                explicit=bool(prefix),
                lines=[line],
            )
            existing = bindings[name]
        else:
            if line not in existing.lines:
                existing.lines.append(line)
            if (existing.base_type, existing.array) != (base_type, array):
                conflicts.append(
                    {
                        "name": name,
                        "line": line,
                        "declared": existing.vex_type,
                        "found": f"{base_type}[]" if array else base_type,
                    }
                )
                # Adopt the explicit one. If both are explicit, keep the one that appeared first.
                if prefix and not existing.explicit:
                    existing.base_type = base_type
                    existing.array = array
                    existing.explicit = True

        end = match.end()
        access = _ACCESS.match(masked, end)
        after = access.end() if access else end
        assign = _ASSIGN.match(masked, after)
        if assign is None:
            existing.read = True
        elif assign.group("op") in ("=",):
            existing.write = True
        else:
            # `+=`, `++` etc. both read and write.
            existing.read = True
            existing.write = True

    return "".join(body), list(bindings.values()), conflicts


def channels(code: str) -> list[dict[str, Any]]:
    """Extract spare parameter candidates from calls like `chf("scale")`.

    vcc's `-u` exports only function signatures as a dialog script and does not look at
    ch() calls (measured). So we scan for them directly here. `chf(some_var)`, where the
    argument is not a string literal, cannot be known statically and is skipped.
    """
    scanned = mask(code, strings=False)
    found: dict[str, dict[str, Any]] = {}
    for match in _CHANNEL.finditer(scanned):
        function = match.group("fn")
        if function not in CHANNEL_TYPES:
            continue
        name = match.group("name")
        if not name:
            continue
        line = _line_of(code, match.start())
        entry = found.get(name)
        if entry is None:
            entry = found[name] = {
                "name": name,
                "function": function,
                "type": CHANNEL_TYPES[function],
                "lines": [],
            }
            if function in RAMP_FUNCTIONS and _VECTOR_CAST.search(scanned, 0, match.start()):
                entry["type"] = "vector"
                entry["ramp"] = "color"
        if line not in entry["lines"]:
            entry["lines"].append(line)
        # If the same name is read by ch functions of different shapes (chf("k") and chv("k")), one
        # parameter cannot satisfy both. Report it instead of quietly creating it with the first function.
        if _channel_shape(function) != _channel_shape(entry["function"]):
            mismatched = entry.setdefault("mismatched", [entry["function"]])
            if function not in mismatched:
                mismatched.append(function)
    return list(found.values())


RAMP_FUNCTIONS = ("chramp", "chrampderiv")
"""ch functions that create a ramp parameter."""


def _channel_shape(function: str) -> str:
    """Spare parameter shape. ch and chf create the same float parameter."""
    if function in ("ch", "chf"):
        return "chf"
    return function


def wrap(
    code: str,
    *,
    attrib_types: Mapping[str, str] | None = None,
) -> tuple[str, list[Binding], list[dict[str, Any]]]:
    """Wrap the snippet into complete CVEX source that can be fed to vcc.

    The wrapper is split by two `#line` labels. This is to tell apart diagnostics from the user code
    and diagnostics from the bindings we generated.
    """
    from .compiler import BINDING_LABEL, USER_LABEL

    body, bindings, conflicts = translate(code, attrib_types=attrib_types)
    parameters = ";\n        ".join(binding.declaration() for binding in bindings)
    signature = (
        f"cvex {CHECK_FUNCTION}(\n        {parameters})"
        if parameters
        else f"cvex {CHECK_FUNCTION}()"
    )

    source = (
        f'#line 1 "{BINDING_LABEL}"\n'
        f"{signature}\n"
        "{\n"
        f"{anchor(body, USER_LABEL)}\n"
        "}\n"
    )
    return source, bindings, conflicts
