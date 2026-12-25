"""Check the repository's static import conventions without importing project code."""

import ast
from importlib.util import resolve_name
from pathlib import Path
lazy from collections.abc import Iterator

_ROOT = Path(__file__).resolve().parents[1]
_SOURCES = ('berries/src', 'pist/src', 'berries/tests', 'pist/tests', 'tests', 'examples')
_RELATIVE = 'Use a single-dot relative import within the current package'

# Dotted names also cover submodules outside the configured package.
MODULE_IMPORTS: dict[str, str | None] = {
    'berries.filesystem': 'fs',
    'glob': None,
    'json': None,
    'operator': 'op',
    'os': None,
    're': None,
    'sqlite3': None,
}


def _module_hint(module: str) -> str:
    alias = MODULE_IMPORTS[module]
    return f'Use import {module}' if alias is None else f'Use import {module} as {alias}'


def _package(path: Path) -> str:
    parts: list[str] = []
    for parent in path.parents:
        if not (parent / '__init__.py').is_file():
            break
        parts.append(parent.name)
    return '.'.join(reversed(parts))


def _within(module: str, package: str) -> bool:
    return module == package or module.startswith(f'{package}.')


def _configured_module(module: str, subpackages: set[str]) -> str | None:
    """Use the nearest configured package for external submodule imports."""
    if '.' not in module:
        return module if module in MODULE_IMPORTS else None
    while '.' in module:
        if module in subpackages:
            return module
        module = module.rpartition('.')[0]
    return None


def _private_module_hint(module: str, package: str, root: Path) -> str | None:
    """Restrict each private module or package to its parent package's tree."""
    if '._' not in module:
        return None
    parts = module.split('.')
    for i, name in enumerate(parts[1:], start=1):
        if not name.startswith('_') or (name.startswith('__') and name.endswith('__')):
            continue
        owner = '.'.join(parts[:i])
        if _within(package, owner):
            continue
        # A from-import can also name an attribute. Check only project modules.
        for source in _SOURCES:
            path = root.joinpath(source, *parts[: i + 1])
            if path.with_suffix('.py').is_file() or (path / '__init__.py').is_file():
                return f'{owner}.{name} is private to {owner}. Use its public API'
    return None


def import_issues(
    tree: ast.Module, package: str, *, root: Path = _ROOT
) -> Iterator[tuple[int, str]]:
    """Yield line numbers and corrections for imports in one package context."""
    subpackages = {name for name in MODULE_IMPORTS if '.' in name and not _within(package, name)}
    parents = {name.rpartition('.')[0] for name in subpackages}
    aliases = {
        alias.asname or alias.name: alias.name
        for statement in tree.body
        if isinstance(statement, ast.Import)
        for alias in statement.names
        if alias.name in parents
    }
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if hint := _private_module_hint(alias.name, package, root):
                    yield alias.lineno, hint
                elif target := _configured_module(alias.name, subpackages):
                    if alias.name != target or alias.asname != MODULE_IMPORTS[target]:
                        yield alias.lineno, _module_hint(target)
                elif package and _within(alias.name, package):
                    yield alias.lineno, _RELATIVE
        elif isinstance(node, ast.ImportFrom):
            if node.level > 1 or (node.level and not package):
                yield node.lineno, 'Use an absolute import outside the current package'
                continue
            module = resolve_name('.' * node.level + (node.module or ''), package)
            if hint := _private_module_hint(module, package, root):
                yield node.lineno, hint
                continue
            for alias in node.names:
                if alias.name.startswith('_') and (
                    hint := _private_module_hint(f'{module}.{alias.name}', package, root)
                ):
                    yield alias.lineno, hint
            if target := _configured_module(module, subpackages):
                yield node.lineno, _module_hint(target)
                continue
            if module in parents:
                found = False
                for alias in node.names:
                    child = f'{module}.{alias.name}'
                    if child in subpackages:
                        yield alias.lineno, _module_hint(child)
                        found = True
                if found:
                    continue
            if not node.level and package and _within(module, package):
                yield node.lineno, _RELATIVE
        elif (
            aliases
            and isinstance(node, ast.Attribute)
            and isinstance(node.value, ast.Name)
            and (parent := aliases.get(node.value.id))
        ):
            target = f'{parent}.{node.attr}'
            if target in subpackages and MODULE_IMPORTS[target] is not None:
                yield node.lineno, _module_hint(target)


def check_imports(root: Path = _ROOT) -> Iterator[str]:
    """Scan source, test and example files and report all violations in path order."""
    for source in _SOURCES:
        for path in sorted((root / source).rglob('*.py')):
            relative = path.relative_to(root).as_posix()
            tree = ast.parse(path.read_text(encoding='utf-8'), filename=relative)
            for line, message in sorted(import_issues(tree, _package(path), root=root)):
                yield f'{relative}:{line}: {message}'


if __name__ == '__main__':
    errors = list(check_imports())
    for error in errors:
        print(error)
    raise SystemExit(bool(errors))
