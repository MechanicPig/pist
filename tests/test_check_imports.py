"""Regression cases for the project's static import conventions."""

import ast
lazy from pathlib import Path

import pytest

from check_imports import MODULE_IMPORTS, check_imports, import_issues


@pytest.mark.parametrize(('module', 'alias'), MODULE_IMPORTS.items())
def test_configured_modules_require_the_specified_import(module: str, alias: str | None) -> None:
    expected = f'import {module}'
    if alias is not None:
        expected += f' as {alias}'
    assert not list(import_issues(ast.parse(expected), 'pist'))
    assert not list(import_issues(ast.parse(f'lazy {expected}'), 'pist'))

    wrong = f'import {module}' if alias is not None else f'import {module} as other'
    for source in (wrong, f'from {module} import member', f'lazy import {module} as unexpected'):
        [(line, message)] = import_issues(ast.parse(source), 'pist')
        assert line == 1
        assert message == f'Use {expected}'


def test_module_rules_match_exact_absolute_names(monkeypatch: pytest.MonkeyPatch) -> None:
    tree = ast.parse('from sample import x\nfrom .sample import y\nimport sample_extra as other')
    monkeypatch.setitem(MODULE_IMPORTS, 'sample', 's')
    assert list(import_issues(tree, 'berries')) == [(1, 'Use import sample as s')]
    monkeypatch.delitem(MODULE_IMPORTS, 'sample')
    assert not list(import_issues(tree, 'berries'))


@pytest.mark.parametrize(
    ('package', 'source'),
    (
        ('berries.game', 'from . import mods'),
        ('berries.game', 'from .dialog.types import Dialog'),
        ('berries.game.dialog', 'from berries.game.maps import Map'),
        ('berries.game', 'from berries.gamebanana import GameBananaClient'),
        ('berries.filesystem', 'from .zip_fs import ZipPath'),
        ('pist.ui', 'lazy from pist.records import models'),
    ),
)
def test_allowed_imports(package: str, source: str) -> None:
    assert not list(import_issues(ast.parse(source), package))


def test_private_modules_are_visible_only_inside_the_owning_package(tmp_path: Path) -> None:
    game = tmp_path / 'berries/src/berries/game'
    dialog = game / 'dialog'
    for package in (game.parent, game, dialog, dialog / 'child', dialog / '_internal'):
        package.mkdir(parents=True)
        (package / '__init__.py').touch()
    (dialog / '_syntax.py').touch()
    (dialog / '_internal/loader.py').touch()
    (dialog / '__main__.py').touch()
    (dialog / '__init__.py').write_text('from ._syntax import is_identifier\n', encoding='utf-8')
    (dialog / 'child/query.py').write_text(
        'from berries.game.dialog._syntax import is_identifier\n'
        'from berries.game.dialog import _internal\n',
        encoding='utf-8',
    )
    (game / '__init__.py').write_text(
        'from .dialog._syntax import DEFINITION_KEY\n'
        'from .dialog import (\n'
        '    is_identifier,\n'
        '    _syntax as syntax,\n'
        ')\n'
        'if TYPE_CHECKING:\n'
        '    from .dialog._internal.loader import Loader\n'
        'def load():\n'
        '    from .dialog import _internal\n'
        'from .dialog import _attribute\n'
        'from .dialog.__main__ import main\n'
        'from third_party._module import value\n',
        encoding='utf-8',
    )
    examples = tmp_path / 'examples'
    examples.mkdir()
    (examples / 'demo.py').write_text(
        'lazy import berries.game.dialog._syntax as syntax\n'
        'import berries.game.dialog._internal.loader\n'
        'from berries.game.dialog import _syntax\n',
        encoding='utf-8',
    )
    errors = list(check_imports(tmp_path))
    assert [error.split(': ', 1)[0] for error in errors] == [
        *(f'berries/src/berries/game/__init__.py:{line}' for line in (1, 4, 7, 9)),
        *(f'examples/demo.py:{line}' for line in (1, 2, 3)),
    ]
    assert all('private to berries.game.dialog' in error for error in errors)
    assert 'dialog._syntax' in errors[0]
    assert 'dialog._internal' in errors[2]


@pytest.mark.parametrize(
    'source',
    (
        'import berries.filesystem',
        'import other, berries.filesystem as files',
        'import berries.filesystem.zip_fs as fs',
        'from berries import filesystem as fs',
        'from berries.filesystem import ZipPath',
        'from berries.filesystem.zip_fs import ZipPath',
        'from . import filesystem',
        'from .filesystem import ZipPath',
    ),
)
def test_external_filesystem_imports_require_the_public_alias(
    source: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(MODULE_IMPORTS, 'berries.filesystem', 'fs')
    [(line, message)] = import_issues(ast.parse(source), 'berries')
    assert line == 1
    assert 'import berries.filesystem as fs' in message


def test_package_rules_follow_alias_changes_and_removal(monkeypatch: pytest.MonkeyPatch) -> None:
    module = 'sample.storage'
    tree = ast.parse(
        'import sample as s\n'
        'import sample.storage as store\n'
        'from sample import storage\n'
        'from sample.storage.backend import Data\n'
        'data = s.storage.Data\n'
    )
    monkeypatch.setitem(MODULE_IMPORTS, module, 'store')
    assert [line for line, _ in import_issues(tree, 'app')] == [3, 4, 5]
    valid = ast.parse('import sample\nimport sample.storage as store\ndata = store.Data')
    assert not list(import_issues(valid, ''))
    assert not list(import_issues(ast.parse('import sample.storage as store'), 'sample'))
    assert not list(import_issues(ast.parse('from .backend import Data'), module))
    monkeypatch.setitem(MODULE_IMPORTS, module, 'db')
    assert list(import_issues(tree, 'app')) == [
        (line, 'Use import sample.storage as db') for line in (2, 3, 4, 5)
    ]
    monkeypatch.delitem(MODULE_IMPORTS, module)
    assert not list(import_issues(tree, 'app'))


def test_scan_reports_all_locations_including_reexports_and_nested_imports(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(MODULE_IMPORTS, 'berries.filesystem', 'fs')
    package = tmp_path / 'berries/src/berries'
    game = package / 'game'
    game.mkdir(parents=True)
    (package / '__init__.py').touch()
    (game / '__init__.py').write_text(
        'from berries.game.maps import Map\n'
        'if TYPE_CHECKING:\n'
        '    import berries.game.dialog as dialog\n'
        'def load():\n'
        '    from .. import filesystem\n',
        encoding='utf-8',
    )
    examples = tmp_path / 'examples'
    examples.mkdir()
    (examples / 'demo.py').write_text('lazy import berries.filesystem as files\n', encoding='utf-8')

    errors = list(check_imports(tmp_path))
    assert [error.split(': ', 1)[0] for error in errors] == [
        'berries/src/berries/game/__init__.py:1',
        'berries/src/berries/game/__init__.py:3',
        'berries/src/berries/game/__init__.py:5',
        'examples/demo.py:1',
    ]
    assert 'relative import' in errors[0]
    assert 'absolute import' in errors[2]
