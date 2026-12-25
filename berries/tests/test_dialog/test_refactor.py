lazy from collections.abc import Callable

import pytest
from collex import CaseFoldDict, FrozenCaseFoldDict
lazy from collex import CaseFoldMapping

from berries.game import dialog
from berries.game.dialog import Document, Entry, ValueLine, cmd, ref


def test_invalid_definition_rename_preserves_all_definitions_and_references() -> None:
    source = 'A={+B}\nB={+A}'
    doc = dialog.compose(source)
    data = dialog.loads(source, mode='raw')
    before = list(data.items())
    changes = CaseFoldDict({'A': '地图', 'B': 'bad-key'})
    with pytest.raises(ValueError, match='bad-key'):
        dialog.rename_many(doc, changes)
    assert dialog.serialize(doc) == source
    with pytest.raises(ValueError, match='bad-key'):
        dialog.rename_many(data, changes)
    assert list(data.items()) == before


def test_unicode_definition_and_undefined_reference_use_different_grammars() -> None:
    source = 'A={+MISSING}'
    doc = dialog.compose(source)
    data = dialog.loads(source, mode='raw')
    for obj in (doc, data):
        dialog.rename(obj, 'A', '地图')
        dialog.rename(obj, 'MISSING', 'not-defined')
    assert dialog.serialize(doc) == dialog.dumps(data) == '地图={+not-defined}'


@pytest.mark.parametrize('mapping', [CaseFoldDict, FrozenCaseFoldDict])
def test_rename_many_is_simultaneous_and_preserves_format(
    mapping: Callable[[dict[str, str]], CaseFoldMapping[str]],
) -> None:
    doc = dialog.compose(
        '# {+A}\n A= alpha {+b}\nB= beta {+  a}\na= duplicate {+MISSING}\n'
        'font= {+A}\nC= {n}{+a} A\n'
    )
    dialog.rename_many(doc, mapping({'a': 'B', 'b': 'A', 'missing': 'C', 'font': 'other'}))
    assert dialog.serialize(doc) == (
        '# {+A}\n B= alpha {+A}\nA= beta {+  B}\nB= duplicate {+C}\nfont= {+A}\nC= {n}{+B} A\n'
    )
    dialog.rename(doc, 'c', 'NEW')
    doc.body[-1].key = 'DIRECT'
    assert dialog.serialize(doc).endswith('B= duplicate {+NEW}\nfont= {+A}\nDIRECT= {n}{+B} A\n')


def test_rename_skips_references_in_the_header() -> None:
    line = 'Unattached {+A} and {portrait {+A}}'
    doc = dialog.compose(f'{line}\nA=Body {{+A}}')
    dialog.rename(doc, 'A', 'B')
    assert dialog.serialize(doc) == f'{line}\nB=Body {{+B}}'


def test_rename_many_is_simultaneous_for_shared_nodes() -> None:
    value = ValueLine(ref('A'))
    entry = Entry('A', [value])
    doc = Document([entry, Entry('B', [value]), entry])
    dialog.rename_many(doc, CaseFoldDict({'A': 'B', 'B': 'A'}))
    assert dialog.serialize(doc) == 'B={+B}\nA={+B}\nB={+B}'


def test_rename_preserves_the_identity_of_definitions_and_references() -> None:
    nested = ref('FACE', '  ')
    direct = ref('A')
    portrait = dialog.PortraitDisplay('madeline ', nested)
    dynamic = cmd(ref('ACTION'))
    line = ValueLine(portrait, dynamic, direct, ' literal {+FACE}')
    entry = Entry('A', [line])
    document = Document([entry])

    dialog.rename_many(document, CaseFoldDict({'a': 'B', 'face': 'MOOD', 'action': 'NEXT'}))
    assert document.body[0] is entry
    assert entry.key == 'B'
    assert entry.value[0] is line
    assert line.parts[0] is portrait
    assert portrait.parts[1] is nested and nested.key == 'MOOD'
    assert line.parts[2] is direct and direct.key == 'B'
    assert dialog.serialize(document) == 'B=[madeline {+  MOOD}]{{+NEXT}}{+B} literal {+FACE}'


def test_rename_many_swaps_definitions_and_preserves_original_reference_spacing() -> None:
    data = CaseFoldDict({'A': '  {+ \tB} [{+UNDEFINED}] plain A\n', 'B': '{portrait {+A}}'})
    alias = data
    dialog.rename_many(data, FrozenCaseFoldDict({'a': 'B', 'b': 'A', 'undefined': 'NEW'}))
    assert data is alias
    assert list(alias.items()) == [
        ('b', '  {+ \tA} [{+NEW}] plain A\n'),
        ('a', '{portrait {+B}}'),
    ]
    dialog.rename(data, 'new', 'external')
    assert alias['b'] == '  {+ \tA} [{+external}] plain A\n'


def test_rename_many_uses_the_last_original_definition_on_collision() -> None:
    data = CaseFoldDict({'A': 'first', 'B': 'middle', 'C': 'last {+A}/{+B}'})
    dialog.rename_many(data, CaseFoldDict({'A': 'C', 'B': 'c'}))
    assert list(data.items()) == [('c', 'last {+C}/{+c}')]
