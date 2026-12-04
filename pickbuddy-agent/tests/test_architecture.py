"""Guard the import boundaries of the modular monolith, including local imports."""

import ast
from graphlib import TopologicalSorter
from importlib.util import resolve_name
from pathlib import Path


def test_module_boundaries():
    root = Path(__file__).resolve().parents[1]
    modules = {
        ".".join(path.relative_to(root).with_suffix("").parts).removesuffix(
            ".__init__"
        ): path
        for path in (root / "buddy").rglob("*.py")
    }
    graph = {}
    for name, path in modules.items():
        package = name if path.stem == "__init__" else name.rpartition(".")[0]
        imports = set()
        for node in ast.walk(ast.parse(path.read_text(encoding="utf8"))):
            if isinstance(node, ast.Import):
                imports.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                base = resolve_name("." * node.level + (node.module or ""), package)
                for alias in node.names:
                    target = f"{base}.{alias.name}"
                    imports.add(target if target in modules else base)
        assert "buddy.main" not in imports, name
        assert not any(m.split(".")[0] in {"scripts", "tests"} for m in imports), name
        graph[name] = imports & modules.keys()
        if name.startswith("buddy.core."):
            assert all(m.startswith("buddy.core.") for m in graph[name]), name
    TopologicalSorter(graph).prepare()
