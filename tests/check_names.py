"""Suggest abbreviations to review in selected Python files, without rewriting names."""

import ast
import builtins
import sys
from pathlib import Path
lazy from collections.abc import Iterator

from pydantic.alias_generators import to_snake

PREFERRED_ABBREVIATIONS = {
    'attribute': 'attr',
    'attributes': 'attrs',
    'initialize': 'init',
    'original': 'orig',
    'separator': 'sep',
    'temporary': 'temp',
}

CONTEXTUAL_ABBREVIATIONS = {
    'database': 'db',
    'declaration': 'decl',
    'dependency': 'dep',
    'directories': 'dirs',
    'directory': 'dir',
    'identifier': 'id',
    'instruction': 'instr',
    'language': 'lang',
    'number': 'num',
    'request': 'req',
    'requirement': 'req',
    'response': 'resp',
    'separators': 'seps',
}


def _suggestion(name: str, role: str) -> str | None:
    if name.startswith('__') and name.endswith('__'):
        return None
    words = to_snake(name.strip('_')).split('_')
    if len(words) == 1 and (role != 'local' or name in vars(builtins)):
        word = words[0]
        if word not in PREFERRED_ABBREVIATIONS:
            options = [full for full, short in CONTEXTUAL_ABBREVIATIONS.items() if short == word]
            return f'spell out {word} ({" or ".join(options)})' if options else None

    changes: list[str] = []
    for word in dict.fromkeys(words):
        if short := PREFERRED_ABBREVIATIONS.get(word):
            action = 'prefer'
        elif short := CONTEXTUAL_ABBREVIATIONS.get(word):
            action = 'prefer' if role == 'local' else 'consider'
        else:
            continue
        if name == word and short in vars(builtins):
            continue
        changes.append(f'{action} {word} -> {short}')
    return ', '.join(changes) or None


def _bindings(node: ast.AST, scope: str | None, seen: set[str]) -> Iterator[tuple[int, str, str]]:
    """Visit declarations and the first assignment of each name in its scope."""
    match node:
        case ast.FunctionDef() | ast.AsyncFunctionDef():
            yield node.lineno, 'function', node.name
            scope, seen = 'local', set()
        case ast.ClassDef():
            yield node.lineno, 'class', node.name
            scope, seen = 'field', set()
        case ast.Lambda() | ast.ListComp() | ast.SetComp() | ast.DictComp() | ast.GeneratorExp():
            scope, seen = 'local', set()
        case ast.arg():
            seen.add(node.arg)
            yield node.lineno, 'parameter', node.arg
        case ast.Global() | ast.Nonlocal():
            seen.update(node.names)
        case (
            ast.Name(ctx=ast.Store(), id=name)
            | ast.ExceptHandler(name=str() as name)
            | ast.MatchAs(name=str() as name)
            | ast.MatchStar(name=str() as name)
            | ast.MatchMapping(rest=str() as name)
        ):
            if scope and name not in seen:
                seen.add(name)
                yield node.lineno, scope, name
        case ast.Attribute(value=ast.Name(id='self' | 'cls') as owner, ctx=ast.Store()):
            key = f'{owner.id}.{node.attr}'
            if key not in seen:
                seen.add(key)
                yield node.lineno, 'field', node.attr
    for child in ast.iter_child_nodes(node):
        yield from _bindings(child, scope, seen)


def name_hints(tree: ast.Module) -> Iterator[tuple[int, str]]:
    """Return suggestions for review, including ambiguous expansions such as req."""
    for line, role, name in _bindings(tree, None, set()):
        if hint := _suggestion(name, role):
            yield line, f'{role} {name!r}: {hint}'


if __name__ == '__main__':
    if not sys.argv[1:]:
        raise SystemExit('Usage: python tests/check_names.py FILE_OR_DIRECTORY ...')
    for arg in sys.argv[1:]:
        target = Path(arg)
        for path in sorted(target.rglob('*.py')) if target.is_dir() else [target]:
            tree = ast.parse(path.read_text(encoding='utf-8'), filename=str(path))
            for line, hint in sorted(name_hints(tree)):
                print(f'{path.as_posix()}:{line}: {hint}')
