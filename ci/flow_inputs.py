#!/usr/bin/env python3
"""Writes the table of what each node a saved workflow may hold declares (desktop/fixer_flows.py: TABLE_FROM and TABLE), from
the picture engine's own source. Run it again when desktop/install.ps1 takes another ComfyUI:

    python -I ci/flow_inputs.py <folder of the unpacked source of that version>

The source is read as text (ast): nothing of it is imported or run. A type that can't be read from the text alone stops it,
named, and nothing is written."""
from __future__ import annotations

import ast
import importlib.util
import re
import sys
import textwrap
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FLOWS, INSTALLER = ROOT / "desktop" / "fixer_flows.py", ROOT / "desktop" / "install.ps1"
PICTURES = ("IMAGE", "LATENT")


class CantRead(Exception):
    pass


def _parse(path: Path) -> ast.Module:
    return ast.parse(path.read_text(encoding="utf-8-sig"))


def _word(node) -> str:
    """The value of a string written out, or ""."""
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else ""


def _last(node) -> str:
    return node.attr if isinstance(node, ast.Attribute) else node.id if isinstance(node, ast.Name) else ""


def _keywords(call) -> dict:
    return {k.arg: k.value for k in call.keywords}


def _argument(call, place: int, name: str):
    return call.args[place] if len(call.args) > place else _keywords(call).get(name)


def definitions(source: Path) -> dict:
    """{node type: [(the module, its class for the old form or its define_schema for the new)]}"""
    out: dict = {}
    for path in [source / "nodes.py", *sorted((source / "comfy_extras").glob("*.py"))]:
        tree = _parse(path)
        classes = {c.name: c for c in tree.body if isinstance(c, ast.ClassDef)}
        for n in ast.walk(tree):
            if isinstance(n, ast.Assign) and any(_last(t) == "NODE_CLASS_MAPPINGS" for t in n.targets) and isinstance(n.value, ast.Dict):
                for key, value in zip(n.value.keys, n.value.values):
                    if _word(key) and _last(value) in classes:
                        out.setdefault(_word(key), []).append((tree, classes[_last(value)]))
            elif isinstance(n, ast.FunctionDef) and n.name == "define_schema":
                for call in ast.walk(n):
                    if isinstance(call, ast.Call) and _last(call.func) == "Schema" and _word(_keywords(call).get("node_id")):
                        out.setdefault(_word(_keywords(call)["node_id"]), []).append((tree, n))
    return out


# ---------------------------------------------------------------- the old form: INPUT_TYPES and RETURN_TYPES

def _member(tree, cls, name: str):
    """A method or a value of the class, or of a base class written in the same file."""
    for x in cls.body:
        if (isinstance(x, ast.FunctionDef) and x.name == name) or (isinstance(x, ast.Assign) and any(_last(t) == name for t in x.targets)):
            return x
    for base in cls.bases:
        for other in tree.body:
            if isinstance(other, ast.ClassDef) and other.name == _last(base) and (found := _member(tree, other, name)):
                return found
    return None


def _old_kind(node) -> str:
    if isinstance(node, ast.Attribute) and _last(node.value) == "IO":
        return node.attr
    return _word(node)                                   # (a list of choices, or one built elsewhere: "")


def classic(tree, cls, uploads) -> tuple:
    types, returns = _member(tree, cls, "INPUT_TYPES"), _member(tree, cls, "RETURN_TYPES")
    said = [r.value for r in ast.walk(types) if isinstance(r, ast.Return)] if types else []
    if len(said) != 1 or not isinstance(said[0], ast.Dict) or returns is None or not isinstance(returns.value, ast.Tuple):
        raise CantRead("INPUT_TYPES or RETURN_TYPES isn't written out")
    inputs = []
    for key, part in zip(said[0].keys, said[0].values):
        if _word(key) == "hidden":                       # (the engine fills these itself; an export writes none)
            continue
        if _word(key) not in ("required", "optional") or not isinstance(part, ast.Dict):
            raise CantRead("an INPUT_TYPES part isn't written out")
        for name, spec in zip(part.keys, part.values):
            if not _word(name) or not isinstance(spec, ast.Tuple) or not spec.elts:
                raise CantRead("an input isn't written out")
            inputs.append((_word(name), _old_kind(spec.elts[0])))
            facts = spec.elts[1] if len(spec.elts) > 1 else None
            if isinstance(facts, ast.Dict) and any(_word(k) in uploads for k in facts.keys):
                inputs.append(("upload", ""))            # the page adds a button for it, and an export writes its value
    return inputs, [_old_kind(x) for x in returns.value.elts]


# ---------------------------------------------------------------- the new form: define_schema

def _kinds(node, local: dict) -> list:
    """What an `io.<Type>.Input(...)` or `.Output(...)` takes or puts out."""
    if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute) or not isinstance(node.func.value, ast.Attribute):
        raise CantRead("an input or output of a form not known")
    kind = node.func.value.attr
    if kind.startswith("Dynamic"):
        raise CantRead(f"{kind}: its inputs are made while it runs")
    if kind != "MatchType":
        return [kind.upper()]
    template = local.get(_last(_keywords(node).get("template")))
    allowed = _argument(template, 1, "allowed_types") if isinstance(template, ast.Call) else None
    if not isinstance(allowed, ast.List):
        raise CantRead("a MatchType whose types aren't written out")
    return [_last(x).upper() for x in allowed.elts]


def _strings(node) -> list:
    """["a", "b"], or [f"a_{i}" for i in range(m, n)]."""
    if isinstance(node, ast.List) and all(_word(x) for x in node.elts):
        return [_word(x) for x in node.elts]
    try:
        (each,), text = node.generators, node.elt.values
        bounds = [ast.literal_eval(x) for x in each.iter.args]
        if _last(each.iter.func) != "range" or each.ifs:
            raise ValueError
        return ["".join(_word(p) or (str(i) if _last(p.value) == _last(each.target) else None) for p in text) for i in range(*bounds)]
    except (AttributeError, TypeError, ValueError):
        raise CantRead("names that aren't written out") from None


def _grown(node, name: str, local: dict, most_by_default: int) -> list:
    """The inputs an Autogrow can hold, by the names a workflow gives them."""
    template = _keywords(node).get("template")
    if not isinstance(template, ast.Call):
        raise CantRead("an Autogrow without its template")
    kinds = _kinds(_argument(template, 0, "input"), local)
    if _last(template.func) == "TemplateNames":
        names = _strings(_argument(template, 1, "names"))
    elif _last(template.func) == "TemplatePrefix":
        most = _argument(template, 3, "max")
        names = [f"{_word(_argument(template, 1, 'prefix'))}{i}" for i in range(ast.literal_eval(most) if most else most_by_default)]
    else:
        raise CantRead("an Autogrow template of a kind not known")
    return [(f"{name}.{n}", kinds[0]) for n in names]


def schema(function, most_by_default: int) -> tuple:
    local = {_last(a.targets[0]): a.value for a in ast.walk(function) if isinstance(a, ast.Assign) and len(a.targets) == 1}
    (call,) = [c for c in ast.walk(function) if isinstance(c, ast.Call) and _last(c.func) == "Schema"]
    said = _keywords(call)
    if (every := said.get("accept_all_inputs")) is not None and getattr(every, "value", True) is not False:
        raise CantRead("it takes inputs of any name")
    listed, puts = said.get("inputs", ast.List([])), said.get("outputs", ast.List([]))
    if not isinstance(listed, ast.List) or not isinstance(puts, ast.List):
        raise CantRead("its inputs or outputs aren't written out")
    inputs = []
    for node in listed.elts:
        kinds = _kinds(node, local)
        name = _word(_argument(node, 0, "id"))
        if not name:
            raise CantRead("an input without a written name")
        if node.func.value.attr == "Autogrow":
            inputs += _grown(node, name, local, most_by_default)
        else:
            inputs.append((name, next((k for k in kinds if k in PICTURES), "")))
            if "upload" in _keywords(node):
                inputs.append(("upload", ""))
    return inputs, [k for node in puts.elts for k in _kinds(node, local)]


def _prefix_default(source: Path) -> int:
    """TemplatePrefix's `max` when a node gives none."""
    for c in ast.walk(_parse(source / "comfy_api" / "latest" / "_io.py")):
        if isinstance(c, ast.ClassDef) and c.name == "TemplatePrefix":
            init = next(f for f in c.body if isinstance(f, ast.FunctionDef) and f.name == "__init__")
            named = dict(zip([a.arg for a in init.args.args][-len(init.args.defaults):], init.args.defaults))
            return ast.literal_eval(named["max"])
    raise SystemExit("TemplatePrefix isn't where it was: nothing written")


# ---------------------------------------------------------------- the table

def rows(source: Path, allowed, uploads) -> dict:
    """{type: (its inputs, those of them that take pictures or latents, the picture or latent kinds it puts out)}"""
    found, most = definitions(source), _prefix_default(source)
    out, bad = {}, []
    for cls in sorted(allowed):
        try:
            if len(found.get(cls, ())) != 1:
                raise CantRead(f"defined {len(found.get(cls, ()))} times")
            (tree, node), = found[cls]
            inputs, puts = classic(tree, node, uploads) if isinstance(node, ast.ClassDef) else schema(node, most)
            out[cls] = (" ".join(n for n, _ in inputs), " ".join(n for n, k in inputs if k in PICTURES),
                        " ".join(dict.fromkeys(k for k in puts if k in PICTURES)))
        except CantRead as e:
            bad.append(f"  {cls}: {e}")
    if bad:
        raise SystemExit("Not read, so nothing is written:\n" + "\n".join(bad))
    return out


def written(version: str, table: dict) -> str:
    lines = [f'TABLE_FROM = "{version}"  # ComfyUI: this line and the table under it are written by ci/flow_inputs.py, never by hand',
             "TABLE = {"]
    for cls, row in table.items():
        head, parts = f'    "{cls}": (', []
        for i, text in enumerate(row):
            chunks = textwrap.wrap(text, 100, break_long_words=False, break_on_hyphens=False) or [""]
            parts.append(("\n" + " " * len(head)).join(f'"{c} "' for c in chunks[:-1]) + ("\n" + " " * len(head) if len(chunks) > 1 else "")
                         + f'"{chunks[-1]}"')
        one = head + ", ".join(parts) + "),"
        lines.append(one if len(one) <= 150 or "\n" in one else head + (",\n" + " " * len(head)).join(parts) + "),")
    return "\n".join(lines + ["}"]) + "\n"


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    source = Path(sys.argv[1])
    version = _word(next(a.value for a in _parse(source / "comfyui_version.py").body if isinstance(a, ast.Assign)))
    takes = re.search(r'^\$ComfyVersion = "([^"]+)"', INSTALLER.read_text(encoding="utf-8-sig"), re.M).group(1)
    if version != takes:
        raise SystemExit(f"That source is ComfyUI {version}; the installer takes {takes}. Nothing written.")
    spec = importlib.util.spec_from_file_location("fixer_flows", FLOWS)     # (Fixer's own: the allow-list)
    flows = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(flows)
    table = rows(source, flows.ALLOWED, flows.UPLOADS)
    text = FLOWS.read_text(encoding="utf-8")
    new, found = re.subn(r"(?ms)^TABLE_FROM = .*?^\}\n", lambda _: written(version, table), text, count=1)
    if not found:
        raise SystemExit("The table's place isn't in fixer_flows.py. Nothing written.")
    FLOWS.write_bytes(new.encode("utf-8"))
    print(f"{len(table)} types from ComfyUI {version} written into {FLOWS.name}")


if __name__ == "__main__":
    main()
