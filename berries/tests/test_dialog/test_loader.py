from io import StringIO
from typing import cast

import pytest
from collex import CaseFoldDict, FrozenCaseFoldDict

from berries.game import dialog
from berries.game.dialog import loads


@pytest.mark.parametrize('source', ['', 'A=one'])
def test_load_and_loads_reject_unknown_mode_before_reading(source: str) -> None:
    mode = cast(dialog.LoadMode, 'unknown')
    with pytest.raises(ValueError, match='Unknown Dialog load mode'):
        dialog.loads(source, mode=mode)
    with StringIO(source) as stream:
        with pytest.raises(ValueError, match='Unknown Dialog load mode'):
            dialog.load(stream, mode=mode)
        assert stream.tell() == 0


def test_loads_handles_comments_continuations_and_references() -> None:
    parsed = loads('# ignored\nBASE=First\nSecond\nTITLE={+BASE} {#f00}Name{n}\n[portrait]Shown\n')
    assert parsed['BASE'] == 'First\fSecond'
    assert parsed['base'] == 'First\fSecond'
    assert parsed['TITLE'] == 'First\fSecond Name\nShown'


def test_load_raw_preserves_body_and_stages_match_read_modes() -> None:
    source = (
        'language=English\r\nCOMMON= World\rHELLO= Hello {+COMMON}\r\n'
        '    [madeline normal]\n    Again  \nEMPTY=\n\tcontinued \n'
        '# not part of the body\nESCAPED=\\# literal\n'
    )
    with StringIO('skipped\n' + source) as stream:
        assert stream.readline() == 'skipped\n'
        raw = dialog.load(stream, mode='raw')
        assert not stream.closed
    expected = {
        'common': ' World',
        'hello': ' Hello {+COMMON}\n    [madeline normal]\n    Again  ',
        'empty': '\n\tcontinued ',
        'escaped': r'\# literal',
    }
    assert dict(raw) == expected
    entries = raw.copy()
    assert dialog.normalize_all(entries) is None
    assert entries == dialog.loads(source, mode='normalized')
    assert entries['HELLO'] == 'Hello {+COMMON}{break}{portrait madeline normal}Again'
    assert dialog.resolve_all(entries) is None
    assert entries == dialog.loads(source, mode='resolved')
    assert entries['HELLO'] == 'Hello World{break}{portrait madeline normal}Again'
    assert dialog.clean_all(entries) is None
    assert dict(entries) == {
        'common': 'World',
        'hello': 'Hello World\fAgain',
        'empty': 'continued',
        'escaped': '# literal',
    }
    assert dialog.loads(source) == dialog.loads(source, mode='cleaned') == entries
    for mode in ('raw', 'normalized', 'resolved', 'cleaned'):
        with StringIO(source) as stream:
            assert dialog.load(stream, mode=mode) == dialog.loads(source, mode=mode)
    assert dict(dialog.loads(source, mode='raw')) == dict(raw) == expected


def test_loads_stops_at_settings_and_cuts_reference_cycles() -> None:
    source = 'A=start {+B}\norder=1\nignored\nB=back {+a}\nSELF={+SELF} ending\nMISSING={+OTHER}\n'
    assert dialog.loads(source, mode='raw')['A'] == 'start {+B}'
    assert dict(dialog.loads(source)) == {
        'a': 'start back [XXX]',
        'b': 'back [XXX]',
        'self': '[XXX] ending',
        'missing': '[XXX]',
    }


def test_clean_uses_game_command_boundaries_and_implicit_breaks() -> None:
    parsed = dialog.loads('A=One\n{*} {~}\nTwo\nB={*}\nText\nC={outer {n}}')
    assert dict(parsed) == {'a': 'One\f Two', 'b': '\fText', 'c': '{outer '}


@pytest.mark.parametrize(
    ('value', 'expected'),
    [
        ('}{n}{break}{unfinished', '}<line><page>{unfinished'),
        ('{outer {n}}', '{outer '),
        ('{left\nright}', '{left\nright}'),
    ],
)
def test_clean_matches_commands_from_the_right(value: str, expected: str) -> None:
    assert dialog.clean(value, newline='<line>', newpage='<page>') == expected


def test_resolve_cuts_cycles_from_the_current_entry() -> None:
    entries = CaseFoldDict({'A': 'start {+A}'})
    assert dialog.resolve(entries['A'], entries) == 'start start [XXX]'
    assert entries['A'] == 'start {+A}'
    dialog.resolve_all(entries)
    assert entries['A'] == 'start [XXX]'

    first = CaseFoldDict({'A': '{+B}a', 'B': '{+A}b'})
    last = CaseFoldDict(reversed(tuple(first.items())))
    dialog.resolve_all(first)
    dialog.resolve_all(last)
    assert dict(first) == {'a': '[XXX]ba', 'b': '[XXX]b'}
    assert dict(last) == {'a': '[XXX]a', 'b': '[XXX]ab'}


@pytest.mark.parametrize(
    ('key', 'diagnostic', 'definition'),
    [
        ('', True, False),
        ('AbC_012', True, True),
        ('1Map', True, True),
        ('地图', False, True),
        ('é', False, True),
        ('K\u0301', False, True),
        ('K\U00010400', False, False),
        ('a.b', False, False),
        ('a\n', False, False),
    ],
)
def test_identifier_rules_match_everest_diagnostics_and_definitions(
    key: str, diagnostic: bool, definition: bool
) -> None:
    assert dialog.is_identifier(key) is definition
    assert dialog.is_identifier(key, ascii=False) is definition
    assert dialog.is_identifier(key, ascii=True) is diagnostic


def test_loads_and_compose_use_everest_definition_characters() -> None:
    accepted = ('K\u0301', 'K\u203f', 'K\u0661', '日本')
    rejected = ('K\u0903', 'K\u20dd', 'K\u200c', 'K\u2160', 'K\u00b2', 'K\U00010400')
    for key in accepted:
        source = f'BASE=first\n{key}=second'
        assert dialog.loads(source, mode='raw')[key] == 'second'
        assert [entry.key for entry in dialog.compose(source).body] == ['BASE', key]
    for key in rejected:
        source = f'BASE=first\n{key}=second'
        assert dict(dialog.loads(source, mode='raw')) == {'base': f'first\n{key}=second'}
        document = dialog.compose(source)
        assert [entry.key for entry in document.body] == ['BASE']
        assert dialog.serialize(document) == source


def test_loads_uses_everest_whitespace_for_text_and_references() -> None:
    source = 'A=answer\n\u00a0B={+\u00a0A}\nC={+\x1cA}\nD=\x1ctext\x1c'
    assert dict(dialog.loads(source)) == {
        'a': 'answer',
        'b': 'answer',
        'c': '[XXX]',
        'd': '\x1ctext\x1c',
    }
    assert dialog.serialize(dialog.compose(source)) == source


def test_text_operations_are_independent_and_preserve_the_environment() -> None:
    env = CaseFoldDict({'FACE': ' happy ', 'ALIAS': '{+face}{n}', 'LOOP': 'start {+LOOP}'})
    frozen = FrozenCaseFoldDict(env)
    assert dialog.normalize(r'  [madeline {+FACE}] \# text{n} ') == (
        '{portrait madeline {+FACE}} # text{n}'
    )
    assert dialog.resolve('  [{+ALIAS}]{break}{+MISSING}', env) == '  [ happy {n}]{break}[XXX]'
    assert dialog.resolve('{+loop}', frozen) == 'start [XXX]'
    assert env['ALIAS'] == '{+face}{n}'
    assert env['LOOP'] == 'start {+LOOP}'
    assert dialog.clean('  [literal] {+ALIAS}{n}{break}', newline='<line>', newpage='<page>') == (
        '  [literal] <line><page>'
    )
    assert dialog.clean_all(env, newline='|', newpage='') is None
    assert dict(env) == {'face': ' happy ', 'alias': '|', 'loop': 'start '}
    assert frozen['ALIAS'] == '{+face}{n}'


def test_normalize_expands_portrait_before_inserting_breaks_and_resolving() -> None:
    source = 'A=First\n  [madeline happy]\n  Last {+MISSING}'
    assert dialog.loads(source, mode='normalized')['A'] == (
        'First{break}{portrait madeline happy}Last {+MISSING}'
    )
    assert dialog.loads(source)['A'] == 'First\fLast [XXX]'
    env = CaseFoldDict({'FACE': 'happy'})
    assert dialog.resolve('[madeline {+FACE}] {+MISSING}', env) == '[madeline happy] [XXX]'
    assert dialog.clean('[madeline happy] [XXX]') == '[madeline happy] [XXX]'
