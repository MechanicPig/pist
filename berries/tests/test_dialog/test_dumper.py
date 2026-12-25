from io import StringIO
from typing import cast

import pytest

from berries.game import dialog


def test_dump_validates_output_keys_after_transformation_before_writing() -> None:
    with pytest.raises(ValueError, match='A-B'):
        dialog.dumps({'A-B': 'text'})
    assert dialog.dumps({'A-B': 'text'}, key=lambda _: '地图_1') == '地图_1=text'
    with StringIO('unchanged') as stream:
        with pytest.raises(ValueError, match='A=B'):
            dialog.dump(
                {'first': '1', 'second': '2'},
                stream,
                key={'first': 'A', 'second': 'A=B'}.__getitem__,
            )
        assert stream.getvalue() == 'unchanged'


def test_dumps_roundtrips_raw_definitions_without_a_trailing_newline() -> None:
    data = dialog.loads(
        '# heading\nB=  speech  \n\t[madeline {+FACE}]\nA=\n   continuation  \nEMPTY=\n',
        mode='raw',
    )
    output = dialog.dumps(data)
    assert output == 'b=  speech  \n\t[madeline {+FACE}]\na=\n   continuation  \nempty='
    assert dialog.loads(output, mode='raw') == data
    assert dialog.dumps({}) == ''


def test_dumps_seps_follow_json_item_and_key_order() -> None:
    data = {'A': '  first', 'B': '\tsecond'}
    assert dialog.dumps(data, separators=('\n\n', '= ')) == 'A= first\n\nB= second'


def test_dump_combines_options_and_keeps_the_stream_open() -> None:
    data = {'first': '  X {portrait madeline {+FACE}}\n    next  ', 'second': '\t{+first}'}
    orig = data.copy()
    names = {'first': 'Z', 'second': 'A'}
    with StringIO('header:') as stream:
        stream.seek(0, 2)
        assert (
            dialog.dump(
                data,
                stream,
                indent='\t',
                separators=('\n\n', '= '),
                sort_keys=True,
                key=names.__getitem__,
                portrait='display',
            )
            is None
        )
        assert not stream.closed
        assert stream.getvalue() == 'header:A= {+first}\n\nZ= X [madeline {+FACE}]\n\tnext  '
    assert data == orig


@pytest.mark.parametrize(('indent', 'prefix'), [(0, ''), (2, '  '), ('--', '--')])
def test_dumps_replaces_only_continuation_indentation(indent: int | str, prefix: str) -> None:
    assert dialog.dumps({'X': '  first\n\t second  '}, indent=indent) == (
        f'X=  first\n{prefix}second  '
    )


def test_dumps_preserves_transformed_key_collisions_and_references() -> None:
    assert dialog.dumps({'a': 'one {+b}', 'b': 'two'}, key=lambda _: 'X') == 'X=one {+b}\nX=two'


def test_dumps_converts_only_equivalent_portrait_forms() -> None:
    value = r'{portrait madeline {+ FACE}}{n}[theo a\]b]'
    display = r'[madeline {+ FACE}]{n}[theo a\]b]'
    command = r'{portrait madeline {+ FACE}}{n}{portrait theo a\]b}'
    assert dialog.dumps({'A': value}, portrait='display') == f'A={display}'
    assert dialog.dumps({'A': value}, portrait='command') == f'A={command}'
    assert dialog.normalize(value) == dialog.normalize(display) == dialog.normalize(command)
    incompatible = '{portrait madeline [face]}'
    assert dialog.dumps({'A': incompatible}, portrait='display') == f'A={incompatible}'
    ambiguous = '{portrait madeline} literal ]'
    assert dialog.dumps({'A': ambiguous}, portrait='display') == f'A={ambiguous}'
    assert dialog.dumps({'A': '[XXX]'}, portrait=None) == 'A=[XXX]'


def test_dumps_keeps_safe_portrait_conversions_on_a_partly_ambiguous_line() -> None:
    value = '{portrait first} stray ] {portrait second {+FACE}}'
    expected = '{portrait first} stray ] [second {+FACE}]'
    assert dialog.dumps({'A': value}, portrait='display') == f'A={expected}'
    assert dialog.normalize(expected) == dialog.normalize(value)


@pytest.mark.parametrize('data', [{}, {'A': 'text'}])
def test_dump_and_dumps_reject_unknown_portrait_format(data: dict[str, str]) -> None:
    portrait = cast(dialog.PortraitFormat, 'unknown')
    with pytest.raises(ValueError, match='Unknown Dialog portrait format'):
        dialog.dumps(data, portrait=portrait)
    with StringIO('unchanged') as stream:
        with pytest.raises(ValueError, match='Unknown Dialog portrait format'):
            dialog.dump(data, stream, portrait=portrait)
        assert stream.getvalue() == 'unchanged'
