#!/usr/bin/env python3
"""Lists every place outside the shared look files where a screen sets its own colour or font size.
Prints file:line and a count. It reports only: the exit code is always 0."""
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
SHARED = {"Theme.swift", "FxParts.swift", "FxRows.swift", "FxPage.swift", "FxSheet.swift", "ModeHeader.swift", "FloatingTabBar.swift"}
NAMED = "red|green|orange|yellow|blue|purple|pink|gray|grey|white|black|brown|cyan|indigo|mint|teal|accentColor"
STYLED = r"(?:foregroundColor|foregroundStyle|tint|fill|background|stroke|strokeBorder|border)\(\s*"
CHECKS = [
    ("own colour", re.compile(r"\bColor\(\s*(?:red:|hex|white:|hue:|\.system|uiColor:)")),
    ("own colour", re.compile(r"\bUIColor\(\s*(?:red:|white:|hue:)")),
    ("named colour", re.compile(STYLED + r"(?:Color)?\.(?:" + NAMED + r")\b")),
    ("named colour", re.compile(r"\bColor\.(?:" + NAMED + r")\b")),
    ("system grey", re.compile(r"foregroundStyle\(\s*\.(?:secondary|tertiary|primary)\b|\bColor\.(?:primary|secondary)\b")),
    ("own font size", re.compile(r"\.font\(\s*\.system\(\s*size:")),
    ("system look", re.compile(r"\.(?:borderedProminent|ultraThinMaterial|regularMaterial|thinMaterial)\b|\.buttonStyle\(\.bordered\)")),
    ("system list", re.compile(r"^\s*(?:List|Form)\s*(?:\(.*\))?\s*\{")),
    ("flame", re.compile(r"\"flame(?:\.fill)?\"")),
]


def code(line):
    """The line without a trailing // comment (a // inside a string stays)."""
    quoted = False
    for i, c in enumerate(line):
        if c == '"' and (i == 0 or line[i - 1] != "\\"):
            quoted = not quoted
        if not quoted and line.startswith("//", i):
            return line[:i]
    return line


def main():
    sys.stdout.reconfigure(encoding="utf-8")        # a Windows console would stop at the first unusual character
    found = {}
    for path in sorted((ROOT / "Fixer").rglob("*.swift")):
        if path.name in SHARED:
            continue
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            text = code(line)
            for kind, pattern in CHECKS:
                if pattern.search(text):
                    print(f"{path.relative_to(ROOT).as_posix()}:{n}: {kind}: {text.strip()[:110]}")
                    found[kind] = found.get(kind, 0) + 1
    for kind, n in sorted(found.items()):
        print(f"{n:5}  {kind}")
    print(f"{sum(found.values()):5}  in all")


main()
