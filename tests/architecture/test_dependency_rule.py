"""Enforce the Dependency Rule: each layer may import only what CLAUDE.md allows.

Imports are read statically with `ast`, so the check needs no network and imports nothing it inspects.
"""

import ast
from collections.abc import Iterator
from pathlib import Path

import pytest

PACKAGE = "retail_agent"
PACKAGE_ROOT = Path(__file__).resolve().parents[2] / "src" / PACKAGE

FORBIDDEN_IMPORTS: dict[str, tuple[str, ...]] = {
    "domain": (
        f"{PACKAGE}.agent",
        f"{PACKAGE}.infra",
        f"{PACKAGE}.cli",
        f"{PACKAGE}.wiring",
        "google",
        "dishka",
        "pandas",
        "rich",
        "prompt_toolkit",
    ),
    "agent": (f"{PACKAGE}.infra", f"{PACKAGE}.cli", f"{PACKAGE}.wiring", "google.cloud", "dishka"),
    "infra": (f"{PACKAGE}.agent", f"{PACKAGE}.cli", f"{PACKAGE}.wiring", "dishka"),
    "cli": (f"{PACKAGE}.infra", "google"),
}


def module_name_of(path: Path) -> str:
    relative = path.relative_to(PACKAGE_ROOT.parent).with_suffix("")
    parts = relative.parts[:-1] if relative.name == "__init__" else relative.parts
    return ".".join(parts)


def resolve_relative(node: ast.ImportFrom, importing_module: str, is_package: bool) -> str:
    package_parts = importing_module.split(".") if is_package else importing_module.split(".")[:-1]
    base = package_parts[: len(package_parts) - (node.level - 1)]
    return ".".join([*base, node.module] if node.module else base)


def imported_modules(path: Path) -> Iterator[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    importing_module = module_name_of(path)
    is_package = path.name == "__init__.py"
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            yield from (alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            yield resolve_relative(node, importing_module, is_package) if node.level else node.module or ""


def is_forbidden(module: str, forbidden_prefixes: tuple[str, ...]) -> bool:
    return any(module == prefix or module.startswith(f"{prefix}.") for prefix in forbidden_prefixes)


def find_violations(layer: str) -> list[str]:
    forbidden_prefixes = FORBIDDEN_IMPORTS[layer]
    return [
        f"{path.relative_to(PACKAGE_ROOT)} imports {module}"
        for path in sorted((PACKAGE_ROOT / layer).rglob("*.py"))
        for module in imported_modules(path)
        if is_forbidden(module, forbidden_prefixes)
    ]


@pytest.mark.parametrize("layer", sorted(FORBIDDEN_IMPORTS))
def test_layer_imports_respect_dependency_rule(layer: str) -> None:
    assert (PACKAGE_ROOT / layer).is_dir(), f"layer package {layer!r} is missing"
    assert find_violations(layer) == []
