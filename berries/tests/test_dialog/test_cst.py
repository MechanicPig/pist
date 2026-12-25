from copy import deepcopy
from io import StringIO
from typing import cast

import pytest

from berries.game import dialog
from berries.game.dialog import BlankLine, Comment, Document, Entry, Reference, ValueLine, cmd, ref


@pytest.mark.parametrize('key', ['', 'A-B', 'A B', 'A=B', 'A\nB', 'K\U00010400'])
def test_serialize_rejects_an_edited_key_that_cannot_be_read_back(key: str) -> None:
    doc = dialog.compose('A=first\nB=second')
    doc.body[1].key = key
    with pytest.raises(ValueError) as caught:
        dialog.serialize(doc)
    assert repr(key) in str(caught.value)


def test_compose_preserves_format_and_assigns_trivia() -> None:
    doc = dialog.compose(
        '  # greeting \r\n\tHELLO= Hello  \r \r# conversation\r\n'
        'WORLD= {+  HELLO}\n    # internal comment \r    World\t\r\n\n'
    )
    assert doc == Document(
        body=[
            Entry(
                'HELLO',
                [ValueLine(' Hello  ')],
                indent='\t',
                leading_lines=[Comment('  # greeting ')],
            ),
            Entry(
                'WORLD',
                [
                    ValueLine(' ', ref('HELLO', '  ')),
                    Comment('    # internal comment '),
                    ValueLine('    World\t'),
                ],
                leading_lines=[BlankLine(' '), Comment('# conversation')],
            ),
        ],
        footer=[BlankLine(), BlankLine()],
    )
    assert dialog.serialize(doc) == (
        '  # greeting \n\tHELLO= Hello  \n \n# conversation\n'
        'WORLD= {+  HELLO}\n    # internal comment \n    World\t\n\n'
    )


def test_compose_reads_from_the_current_stream_position_without_closing_it() -> None:
    text = '# comment\nA= {+B}\n'
    with StringIO('ignored\n' + text) as stream:
        assert stream.readline() == 'ignored\n'
        assert dialog.compose(stream) == dialog.compose(text)
        assert not stream.closed
        assert stream.read() == ''


@pytest.mark.parametrize(
    ('text', 'header', 'footer'),
    [
        ('A=', [], []),
        ('A=\n', [], [BlankLine()]),
        ('A=\n\n', [], [BlankLine(), BlankLine()]),
        ('# comment\n \n', [Comment('# comment'), BlankLine(' '), BlankLine()], []),
        ('unattached\n', [ValueLine('unattached'), BlankLine()], []),
        ('\n', [BlankLine(), BlankLine()], []),
        ('', [], []),
    ],
)
def test_compose_keeps_final_line_fragments(
    text: str, header: list[ValueLine | dialog.Trivia], footer: list[dialog.Trivia]
) -> None:
    doc = dialog.compose(text)
    assert doc.header == header
    assert doc.footer == footer
    assert dialog.serialize(doc) == text
    if doc.body:
        assert doc.body[0].value == [ValueLine()]


def test_compose_splits_only_cr_and_lf() -> None:
    text = 'A=One\u2028Two\u2029Three\vFour\x85Five'
    doc = dialog.compose(text)
    assert doc.body[0].value == [ValueLine(text[2:])]
    assert dialog.serialize(doc) == text


def test_compose_assigns_trivia_after_unattached_text_to_first_entry() -> None:
    text = '# comment 1\ninvalid value line 1\n\n# comment 2\nfirst_entry= hello'
    doc = dialog.compose(text)
    assert doc.header == [Comment('# comment 1'), ValueLine('invalid value line 1')]
    assert doc.body == [
        Entry(
            'first_entry',
            [ValueLine(' hello')],
            leading_lines=[BlankLine(), Comment('# comment 2')],
        )
    ]
    assert dialog.serialize(doc) == text
    assert dict(dialog.loads(text, mode='raw')) == {'first_entry': ' hello'}


def test_compose_preserves_part_spelling_and_repr() -> None:
    doc = dialog.compose(r'A=Hi {+ NAME}{n} [a\]b]\# {unclosed')
    assert doc.body[0].value == [
        ValueLine(
            'Hi ', ref('NAME', ' '), cmd('n'), ' ', dialog.PortraitDisplay(r'a\]b'), r'\# {unclosed'
        )
    ]
    assert dialog.serialize(doc) == r'A=Hi {+ NAME}{n} [a\]b]\# {unclosed'
    assert ref is Reference
    assert cmd is dialog.Command
    assert repr(ValueLine('Hello', '', ' ', 'World')) == "ValueLine('Hello World')"
    assert repr(ValueLine('', ref('NAME'), '')) == "ValueLine(Reference(key='NAME', spacing=''))"
    assert repr(ValueLine()) == 'ValueLine()'
    assert repr(cmd('', 'br', '', 'eak')) == "Command('break')"
    portrait = dialog.PortraitDisplay('mad', 'eline ', ref('FACE'), '')
    assert repr(portrait) == "PortraitDisplay('madeline ', Reference(key='FACE', spacing=''))"


@pytest.mark.parametrize(
    ('spelling', 'node'),
    [
        ('{portrait madeline {+FACE}}', cmd('portrait madeline ', ref('FACE'))),
        ('[madeline {+FACE}]', dialog.PortraitDisplay('madeline ', ref('FACE'))),
        ('{{+ACTION}}', cmd(ref('ACTION'))),
    ],
)
def test_compose_keeps_references_in_commands_and_portrait_displays(
    spelling: str, node: dialog.Command | dialog.PortraitDisplay
) -> None:
    source = f'A=before {spelling} after\n'
    document = dialog.compose(source)
    assert document.body[0].value == [ValueLine('before ', node, ' after')]
    assert dialog.serialize(document) == source


def test_serialize_rejects_unknown_and_nested_command_parts() -> None:
    line = ValueLine()
    document = Document([Entry('A', [line])])
    line.parts.append(cast(dialog.Part, object()))
    with pytest.raises(TypeError, match='Dialog'):
        dialog.serialize(document)
    command = cmd('portrait')
    line.parts[:] = [command]
    command.parts.append(cast(dialog.CommandPart, cmd('n')))
    with pytest.raises(TypeError, match='Dialog'):
        dialog.serialize(document)


def test_serialize_keeps_header_when_moving_entries_and_their_trivia() -> None:
    doc = dialog.compose(
        '# heading\n{+A}\n# about A\nA=one\n# inside A\n  more\n\n# about B\nB=two\n# footer\n'
    )
    assert doc.header == [Comment('# heading'), ValueLine(ref('A'))]
    doc.body.insert(0, doc.body.pop())
    assert dialog.serialize(doc) == (
        '# heading\n{+A}\n\n# about B\nB=two\n# about A\nA=one\n# inside A\n  more\n# footer\n'
    )
    copy = deepcopy(doc.body[1])
    del doc.body[1]
    assert dialog.serialize(doc) == '# heading\n{+A}\n\n# about B\nB=two\n# footer\n'
    assert dialog.serialize(Document([copy])) == '# about A\nA=one\n# inside A\n  more'
