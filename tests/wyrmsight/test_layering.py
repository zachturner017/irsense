"""The engine never imports the game (technical doc, "Dependency rule"); irsense/cli.py is the one entry-point exception
(PLAN.md W3), and it imports the game lazily inside the `wyrmsight` command."""
import ast
import subprocess
import sys
from pathlib import Path

import irsense

PKG = Path(irsense.__file__).resolve().parent
EXEMPT = {"cli.py"}


def _engine_modules():
    return sorted(p for p in PKG.rglob("*.py") if "wyrmsight" not in p.relative_to(PKG).parts)


def _imports_game(tree: ast.AST, rel_parts: tuple) -> list[int]:
    hits = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            hits += [node.lineno for a in node.names if a.name.split(".")[:2] == ["irsense", "wyrmsight"]]
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            if node.level == 0:
                if mod.split(".")[:2] == ["irsense", "wyrmsight"] or (mod == "irsense" and any(a.name == "wyrmsight" for a in node.names)):
                    hits.append(node.lineno)
            else:
                # resolve the relative import against the module's package inside irsense
                pkg = list(rel_parts[:-1])
                base = pkg[:len(pkg) - (node.level - 1)] if node.level > 1 else pkg
                target = base + (mod.split(".") if mod else [])
                if target[:1] == ["wyrmsight"] or (not target and any(a.name == "wyrmsight" for a in node.names)):
                    hits.append(node.lineno)
    return hits


def test_no_engine_module_imports_the_game():
    bad = []
    for p in _engine_modules():
        rel = p.relative_to(PKG).parts
        if p.name in EXEMPT and len(rel) == 1:
            continue
        hits = _imports_game(ast.parse(p.read_text()), rel)
        bad += [f"{p.relative_to(PKG)}:{ln}" for ln in hits]
    assert bad == [], f"engine modules import irsense.wyrmsight: {bad}"


def test_detector_finds_a_violation():
    for src in ("from .wyrmsight import loader", "import irsense.wyrmsight.model", "from irsense import wyrmsight",
                "from . import wyrmsight", "from irsense.wyrmsight.ledger import Ledger"):
        assert _imports_game(ast.parse(src), ("irst.py",)), src
    assert not _imports_game(ast.parse("from .attribution import STAGES\nimport irsense.irst"), ("irst.py",))


def test_cli_imports_the_game_only_inside_a_function():
    tree = ast.parse((PKG / "cli.py").read_text())
    top = [n for n in tree.body if isinstance(n, (ast.Import, ast.ImportFrom))]
    assert not _imports_game(ast.Module(body=top, type_ignores=[]), ("cli.py",))
    assert _imports_game(tree, ("cli.py",))          # the lazy dispatch exists


def test_importing_the_engine_does_not_load_the_game():
    mods = sorted(".".join(("irsense",) + p.relative_to(PKG).with_suffix("").parts) for p in _engine_modules()
                  if p.name not in ("__main__.py",))
    code = ("import sys, importlib\n"
            f"for m in {mods!r}: importlib.import_module(m)\n"
            "print('irsense.wyrmsight' in sys.modules)\n")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120)
    assert out.returncode == 0, out.stderr
    assert out.stdout.strip() == "False"
