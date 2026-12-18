"""Collab's editable domain values, lazy sessions and opaque extension boundaries."""

from io import StringIO

import pytest
import yaml
from lxml import etree
from pydantic import ValidationError

from berries.game.duration import Duration
from berries.game.levels import LevelSide
from berries.game.saves.codecs.xml import tree
from berries.game.saves.files.collab_utils2 import CollabUtils2Save
from berries.game.saves.lazy_session import LazySession
from berries.game.saves.progress.session import Session
from berries.game.saves.unknown import UnknownSaveFieldError
from test_support.save_docs import parsed_session, read_save, save_bytes


def test_has_value_tracks_parsing_assignment_and_deletion_without_loading() -> None:
    xml = parsed_session('Map', LevelSide.C).tostring()
    pending = LazySession('Map', xml)
    assert not pending.has_value
    assert pending.tostring() == xml
    assert not pending.has_value
    session = pending.value
    assert pending.has_value and pending.value is session
    del pending.value
    assert not pending.has_value
    replacement = parsed_session('Map', LevelSide.A)
    pending.value = replacement
    assert pending.has_value and pending.value is replacement
    del pending.value
    assert not pending.has_value
    assert pending.value is not session and pending.value.side is LevelSide.C


def test_collab_all_declared_values_round_trip() -> None:
    doc = read_save(
        CollabUtils2Save,
        'SpeedBerryPBs: &pbs {"01": 170000}\n'
        'OpenedMiniHeartDoors: ["01"]\n'
        'CombinedRainbowBerries: [Lobby]\n'
        'CompletedWarpPedestalSIDs: [Map]\n'
        'LearnedTech: {"01": [WaveDash]}\n'
        'SpeedberryOptionMessageShown: true\n'
        'VisitedLobbyPositions: {Lobby: "AAE="}\n'
        'RevealMap: true\nPauseVisitingPoints: false\nShowVisitedPoints: true\n',
    )
    assert doc.speed_berry_pbs == {'01': Duration.from_timer_frames(1)}
    assert doc.opened_mini_heart_doors == {'01'}
    assert doc.combined_rainbow_berries == {'Lobby'}
    assert doc.completed_warp_pedestals == {'Map'}
    assert doc.learned_tech == {'01': {'WaveDash'}}
    assert doc.speedberry_option_message_shown
    assert doc.visited_lobby_positions == {'Lobby': 'AAE='}
    assert doc.reveal_map and not doc.pause_visiting_points and doc.show_visited_points
    doc.speedberry_option_message_shown = False
    doc.visited_lobby_positions['Lobby'] = 'AgM='
    doc.reveal_map = False
    doc.pause_visiting_points = True
    doc.show_visited_points = False
    doc.speed_berry_pbs['01'] = Duration.from_timer_frames(2)
    doc.opened_mini_heart_doors.clear()
    doc.combined_rainbow_berries.add('Next')
    doc.completed_warp_pedestals.clear()
    doc.learned_tech['01'].add('Hyper')
    encoded = save_bytes(doc)
    restored = read_save(CollabUtils2Save, encoded)
    assert restored.speed_berry_pbs == doc.speed_berry_pbs
    assert restored.opened_mini_heart_doors == set()
    assert restored.combined_rainbow_berries == {'Lobby', 'Next'}
    assert restored.completed_warp_pedestals == set()
    assert restored.learned_tech == {'01': {'WaveDash', 'Hyper'}}
    assert not restored.speedberry_option_message_shown
    assert restored.visited_lobby_positions == {'Lobby': 'AgM='}
    assert not restored.reveal_map and restored.pause_visiting_points
    assert not restored.show_visited_points


def test_collab_query_is_lazy_and_loaded_output_uses_canonical_session_values() -> None:
    xml = (
        '<Session InArea="true" Level="r" Time="000170000" Deaths="02" '
        'DeathsInCurrentLevel="0"><Area SID="Map" Mode="Normal"/>'
        '<RespawnPoint><X>8.000</X><Y>16.000</Y></RespawnPoint>'
        '<Flags><string>keep</string></Flags><OldStats SID="Map"><Modes><AreaModeStats/><AreaModeStats/><AreaModeStats/></Modes></OldStats></Session>'
    )
    doc = read_save(
        CollabUtils2Save,
        yaml.safe_dump({'SessionsPerLevel': {'Map': xml, 'Bad': '<bad'}}),
    )
    assert len(doc.sessions) == 2
    assert 'Map' in doc.sessions
    session = doc.sessions['Map'].value
    assert session.side is LevelSide.A
    with pytest.raises(ValueError):
        save_bytes(doc)
    del doc.sessions['Bad']
    assert yaml.safe_load(save_bytes(doc))['SessionsPerLevel']['Map'] == session.tostring()
    session.deaths = 3
    encoded = yaml.safe_load(save_bytes(doc))['SessionsPerLevel']
    root = etree.fromstring(encoded['Map'])
    assert root.get('Deaths') == '3' and root.get('Time') == '170000'
    assert root.findtext('RespawnPoint/X') == '8'
    assert root.findtext('Flags/string') == 'keep'


def test_collab_keyed_dict_does_not_parse_xml_to_load_iterate_or_copy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    data = yaml.safe_dump(
        {
            'SessionsPerLevel': {
                'Map': '<Session InArea="true" Level="r" Time="0" Deaths="0" DeathsInCurrentLevel="0"><Area SID="Map" Mode="BSide"/><OldStats SID="Map"><Modes><AreaModeStats/><AreaModeStats/><AreaModeStats/></Modes></OldStats></Session>',
                'Bad': '<broken',
            }
        },
        sort_keys=False,
    )

    def fail(data: str | bytes) -> etree.ElementTree:
        raise AssertionError('Building or copying the SID index must not parse session XML.')

    with monkeypatch.context() as patch:
        patch.setattr(tree, 'parse', fail)
        doc = read_save(CollabUtils2Save, data)
        assert list(doc.sessions) == ['Map', 'Bad']
        assert [value.sid for value in doc.sessions.values()] == ['Map', 'Bad']
        copied = doc.sessions.copy()
        assert copied['Map'] is doc.sessions['Map']
        assert list(copied.items()) == list(doc.sessions.items())
        assert doc.sessions.get('Bad') is copied['Bad']
    assert doc.sessions['Map'].value.side is LevelSide.B
    with pytest.raises(ValueError, match='Bad'):
        doc.sessions['Bad'].value  # noqa: B018


@pytest.mark.parametrize(
    'data',
    (
        'SpeedBerryPBs: {Map: invalid}',
        'OpenedMiniHeartDoors: {}',
        'CombinedRainbowBerries: [[bad]]',
        'CompletedWarpPedestalSIDs: {bad: data}',
        'LearnedTech: {Collab: {bad: data}}',
    ),
)
def test_collab_known_shapes_are_validated_without_loading_sessions(data: str) -> None:
    with pytest.raises(ValueError):
        read_save(CollabUtils2Save, data)


def test_collab_failed_output_validation_never_updates_the_file() -> None:
    original = 'SpeedBerryPBs: {Map: 170000}\n'
    with StringIO(original) as stream:
        doc = CollabUtils2Save.read(stream)
        doc.speed_berry_pbs['Map'] = Duration.from_seconds(1 / 3)
        with pytest.raises(ValueError):
            doc.write(stream)
        assert stream.getvalue() == original


@pytest.mark.parametrize(
    ('xml', 'message'),
    [
        ('<Session malformed', 'Invalid XML'),
        (
            (
                '<Session Level="room" Time="0" Deaths="0" DeathsInCurrentLevel="0">'
                '<Area/><OldStats SID="Map"><Modes><AreaModeStats/><AreaModeStats/>'
                '<AreaModeStats/></Modes></OldStats></Session>'
            ),
            'Area/SID',
        ),
    ],
)
def test_collab_deferred_failure_keeps_input_and_reports_expected_sid(
    xml: str,
    message: str,
) -> None:
    doc = read_save(CollabUtils2Save, yaml.safe_dump({'SessionsPerLevel': {'Map': xml}}))
    pending = doc.sessions['Map']
    for _ in range(2):
        with pytest.raises(ValueError, match=message) as reading:
            pending.value  # noqa: B018
        assert reading.value.__notes__ == ["While reading SessionsPerLevel['Map']."]
        assert not pending.has_value
        assert pending.orig_xml == xml
        with pytest.raises(type(reading.value), match=message) as writing:
            save_bytes(doc)
        assert writing.value.__notes__ == reading.value.__notes__
        assert not pending.has_value


def test_misplaced_sessions_can_be_inspected_and_swapped_before_writing() -> None:
    a = parsed_session('A', LevelSide.A, room='start', deaths=2)
    b = parsed_session('B', LevelSide.B, room='end', deaths=7)
    xml = {'A': b.tostring(), 'B': a.tostring()}
    doc = CollabUtils2Save.fromstring(yaml.safe_dump({'SessionsPerLevel': xml}))
    first, second = doc.sessions['A'], doc.sessions['B']
    with StringIO('unchanged') as stream:
        with pytest.raises(ValueError, match='key/SID mismatch'):
            doc.write(stream)
        assert stream.getvalue() == 'unchanged'
        assert not first.has_value and not second.has_value

        assert first.sid == 'A' and first.value == b
        assert second.sid == 'B' and second.value == a
        assert first.has_value and second.has_value
        misplaced = first.value
        with pytest.raises(ValueError, match='key/SID mismatch'):
            first.value = misplaced
        assert first.value is misplaced
        with pytest.raises(ValueError, match='key/SID mismatch'):
            doc.write(stream)
        assert stream.getvalue() == 'unchanged'

    first.value, second.value = second.value, first.value
    restored = CollabUtils2Save.fromstring(doc.tostring())
    assert restored.sessions['A'].value == a
    assert restored.sessions['B'].value == b
    del first.value
    assert first.value == b and first.orig_xml == xml['A']
    with pytest.raises(ValueError, match='key/SID mismatch'):
        doc.tostring()


def test_session_note_preserves_the_validation_error_and_field_location() -> None:
    root = parsed_session('Map', LevelSide.A).to_xml()
    mode = root.find('OldStats/Modes/AreaModeStats')
    assert mode is not None
    mode.set('Deaths', '-1')
    pending = LazySession('Map', etree.tostring(root, encoding='unicode'))
    with pytest.raises(ValidationError) as caught:
        pending.value  # noqa: B018
    assert caught.value.errors()[0]['loc'] == ('Deaths',)
    assert caught.value.__notes__ == ["While reading SessionsPerLevel['Map'].OldStats.Modes[0]."]


@pytest.mark.parametrize(
    ('fragment', 'location'),
    [
        ('<Area/>', 'Area'),
        ('<OldStats/>', 'OldStats.@ID'),
        ('<OldStats ID="bad"/>', 'OldStats.@ID'),
        ('<OldStats SID="Map" ID="bad"/>', 'OldStats.@ID'),
        ('<OldStats SID="Map" Cassette="bad"/>', 'OldStats.@Cassette'),
        ('<OldStats SID="Map"><Modes/><Modes/></OldStats>', 'OldStats.Modes'),
        ('<Sliders><Slider/></Sliders>', 'Sliders[0].@Name'),
        (
            '<Sliders><Slider Name="a"/><Slider Name="b" Value="bad"/></Sliders>',
            'Sliders[1].@Value',
        ),
    ],
)
def test_session_decoder_identifies_the_failed_read_for_both_entry_points(
    fragment: str, location: str
) -> None:
    xml = (
        '<Session Level="room" Time="0" Deaths="0" DeathsInCurrentLevel="0">'
        f'<Area SID="Map"/>{fragment}</Session>'
    )
    path = "SessionsPerLevel['Map']"
    with pytest.raises(ValueError) as direct:
        Session.from_xml(tree.parse(xml).getroot(), path=path)
    assert direct.value.__notes__ == [f'While reading {path}.{location}.']
    pending = LazySession('Map', xml)
    with pytest.raises(type(direct.value)) as lazy:
        pending.value  # noqa: B018
    assert lazy.value.__notes__ == direct.value.__notes__
    assert not pending.has_value


def test_lazy_session_does_not_repeat_the_unknown_field_path() -> None:
    pending = LazySession('Map', '<Session><OldStats SID="Map" Future="1"/></Session>')
    with pytest.raises(UnknownSaveFieldError) as caught:
        pending.tostring()
    assert caught.value.path == "SessionsPerLevel['Map'].OldStats.@Future"
    assert not getattr(caught.value, '__notes__', ())


@pytest.mark.parametrize('read_first', [False, True])
def test_collab_session_replacement_preserves_the_original_input(read_first: bool) -> None:
    xml = parsed_session('Map', LevelSide.A, room='original').tostring()
    doc = read_save(CollabUtils2Save, yaml.safe_dump({'SessionsPerLevel': {'Map': xml}}))
    pending = doc.sessions['Map']
    if read_first:
        assert pending.value.room == 'original'
    replacement = parsed_session('Map', LevelSide.B)
    pending.value = replacement
    assert pending.value is replacement and pending.orig_xml == xml
    replacement.room = 'edited'
    with pytest.raises(ValueError, match='SID mismatch'):
        pending.value = parsed_session('Other', LevelSide.A)
    assert pending.value is replacement
    restored = read_save(CollabUtils2Save, save_bytes(doc))
    assert restored.sessions['Map'].value == replacement
    del pending.value
    assert pending.value.room == 'original' and pending.value.side is LevelSide.A


def test_replacing_invalid_xml_does_not_require_decoding_it() -> None:
    pending = LazySession('Map', '<broken')
    with pytest.raises(ValueError, match='SID mismatch'):
        pending.value = parsed_session('Other', LevelSide.A)
    with pytest.raises(AttributeError):
        del pending.value
    replacement = parsed_session('Map', LevelSide.C)
    pending.value = replacement
    assert pending.tostring() == replacement.tostring()
    del pending.value
    with pytest.raises(ValueError, match='Invalid XML'):
        pending.value  # noqa: B018


def test_collab_session_deletion_discards_edits_and_reparses_original() -> None:
    xml = parsed_session('Map', LevelSide.A, room='original').tostring()
    doc = read_save(CollabUtils2Save, yaml.safe_dump({'SessionsPerLevel': {'Map': xml}}))
    pending = doc.sessions['Map']
    with pytest.raises(AttributeError):
        del pending.value
    session = pending.value
    session.room = 'edited'
    assert pending.value is session
    assert yaml.safe_load(save_bytes(doc))['SessionsPerLevel']['Map'] != xml
    del pending.value
    assert yaml.safe_load(save_bytes(doc))['SessionsPerLevel']['Map'] == xml
    with pytest.raises(AttributeError):
        del pending.value
    restored = pending.value
    assert restored is not session and restored.room == 'original'
    assert session.room == 'edited' and pending.orig_xml == xml


def test_collab_new_unevaluated_value_does_not_reuse_old_input() -> None:
    doc = read_save(CollabUtils2Save, 'SessionsPerLevel: {Map: "<broken"}')
    doc.sessions.add(LazySession('Map', parsed_session('Map', LevelSide.C, deaths=3).tostring()))
    restored = read_save(CollabUtils2Save, save_bytes(doc))
    assert restored.sessions['Map'].value.side is LevelSide.C
    assert restored.sessions['Map'].value.deaths == 3


def test_failed_session_evaluation_leaves_no_cache_to_delete() -> None:
    pending = LazySession('Map', '<broken')
    assert not pending.has_value
    with pytest.raises(ValueError):
        pending.value  # noqa: B018
    assert not pending.has_value
    with pytest.raises(AttributeError):
        del pending.value
    with pytest.raises(ValueError):
        pending.tostring()


def test_lazy_session_keeps_its_index_and_raw_text_stable() -> None:
    pending = LazySession('Map', '<broken')
    assert pending.sid == 'Map' and pending.orig_xml == '<broken'
    for name in ('sid', 'orig_xml', 'has_value'):
        with pytest.raises(AttributeError):
            setattr(pending, name, 'Other')
    with pytest.raises(ValueError):
        pending.tostring()
    with pytest.raises(ValueError, match='SID'):
        LazySession('', '<broken')
