"""The import graph, asserted rather than described. Doc 06 §2, §11.

Doc 06 has claimed **0 import cycles, verified by an AST detector** since the
build. The claim is true; the detector was not in the repository, which §11 says
is worse than not claiming it — the same fault that had the random-order claim
withdrawn. This is the detector.

**It measures modules and top-level imports, which is the level that matters.**
A Python circular import fails at *file* granularity and only when the import
runs as the module loads. At *app* granularity this codebase has many loops on
paper — `orders` and `picking`, `returns` and `integration` — and none of them
is a defect: each is either a string foreign key naming a model, or a
data-carrying import of `Y.models` by `X.services` where the reverse edge is
`Y.services` importing nothing back, or a deliberate function-local import. Doc
06 §2's graph and the notes beside it are about that coarser picture. Asserting
*that* would fail today for reasons nobody wants changed.

What this catches is the real one: two modules that import each other while
loading, which raises `ImportError` on whichever is unlucky enough to be first —
usually under a test that has nothing to do with either.
"""

from __future__ import annotations

import ast
from collections import defaultdict
from pathlib import Path

APPS = Path(__file__).resolve().parent.parent / "apps"


def _module_name(path: Path) -> str:
    name = "apps." + ".".join(path.relative_to(APPS).with_suffix("").parts)
    return name.removesuffix(".__init__")


def _import_graph() -> dict[str, set[str]]:
    """Every module under `apps/`, and what each imports **as it loads**.

    Migrations are excluded: they import historical model states by design and
    are never imported by anything.
    """
    modules = {
        _module_name(path): path
        for path in APPS.rglob("*.py")
        if "migrations" not in path.parts and "__pycache__" not in path.parts
    }

    graph: dict[str, set[str]] = defaultdict(set)
    for name, path in modules.items():
        # `tree.body` only, never `ast.walk`. An import inside a function runs
        # when the function is called, long after every module has loaded, and
        # is the standard way out of a loop that has to exist — counting those
        # would report cycles that cannot happen.
        for node in ast.parse(path.read_text(encoding="utf-8")).body:
            targets: list[str] = []
            if isinstance(node, ast.ImportFrom) and node.module:
                targets.append(node.module)
            elif isinstance(node, ast.Import):
                targets += [alias.name for alias in node.names]

            for target in targets:
                # `from apps.catalog.models import Article` names a module;
                # `from apps.catalog import services` names its parent plus an
                # attribute. Try both, nearest first.
                for candidate in (target, target.rsplit(".", 1)[0]):
                    if candidate in modules and candidate != name:
                        graph[name].add(candidate)
                        break
    return graph


def test_no_module_imports_itself_in_a_circle():
    """A cycle here is an `ImportError` waiting for the wrong test to run first."""
    graph = _import_graph()
    colour: dict[str, str] = {}
    cycles: list[list[str]] = []

    def walk(module: str, path: list[str]) -> None:
        colour[module] = "open"
        path.append(module)
        for imported in sorted(graph[module]):
            if colour.get(imported) == "open":
                cycles.append(path[path.index(imported) :] + [imported])
            elif imported not in colour:
                walk(imported, path)
        path.pop()
        colour[module] = "closed"

    for module in sorted(graph):
        if module not in colour:
            walk(module, [])

    assert cycles == [], "\n".join(" -> ".join(cycle) for cycle in cycles)


def test_the_graph_is_actually_being_read():
    """A detector that silently finds no modules passes for ever.

    The failure this guards against is a rename or a move leaving `APPS`
    pointing at nothing — after which the assertion above holds vacuously and
    reports a property nobody is checking.
    """
    graph = _import_graph()

    # Modules with at least one import of another `apps/` module — 45 of them
    # today. The floor is loose on purpose: it is here to catch zero, not to be
    # updated every time a file is added.
    assert len(graph) > 30
    assert "apps.returns.services" in graph
    # The data-carrying edge every returns rule depends on. If this disappears,
    # either the layout changed or the detector stopped seeing imports.
    assert "apps.picking.models" in graph["apps.returns.services"]
