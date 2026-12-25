"""Unknown-field policies are independent of value validation and warning filters."""

import warnings
from contextvars import copy_context
from io import StringIO
lazy from collections.abc import Callable

import pytest
import yaml
from lxml import etree

from berries.game.saves.codecs.xml import tree
from berries.game.saves.codecs.yaml import nodes as yaml_nodes
from berries.game.saves.files.collab_utils2 import CollabUtils2Save
from berries.game.saves.files.communal_helper import CommunalHelperSave
from berries.game.saves.files.enders_blender import EndersBlenderSave
from berries.game.saves.files.main import MainSave
from berries.game.saves.progress.level import LevelProgress
from berries.game.saves.progress.session import Session
from berries.game.saves.unknown import (
    UnknownSaveFieldError,
    UnknownSaveFieldWarning,
    report_unknown_field,
    unknown_fields_context,
)


@pytest.mark.parametrize('save_type', [CollabUtils2Save, CommunalHelperSave, EndersBlenderSave])
def test_unknown_fields_default_to_error_and_warn_explicitly_drops_them(
    save_type: type[CollabUtils2Save | CommunalHelperSave | EndersBlenderSave],
) -> None:
    path = f'{save_type.__name__}.Future'
    data = 'Future: !extension {text: "01", other: [true, 2]}\n'
    with pytest.raises(UnknownSaveFieldError) as caught:
        save_type.fromstring(data)
    assert caught.value.path == path
    with unknown_fields_context(warn=True), pytest.warns(UnknownSaveFieldWarning) as recorded:
        save = save_type.fromstring(data)
    assert len(recorded) == 1
    assert isinstance(recorded[0].message, UnknownSaveFieldWarning)
    assert recorded[0].message.path == path
    assert 'Future' not in yaml.safe_load(save.tostring())


def test_unknown_field_warning_points_to_the_reporting_call() -> None:
    with unknown_fields_context(warn=True), pytest.warns(UnknownSaveFieldWarning) as recorded:
        report_unknown_field('Save.Future')
    assert recorded[0].filename == __file__


def test_filters_only_apply_when_unknown_fields_are_warnings() -> None:
    with warnings.catch_warnings(record=True, action='ignore') as recorded:
        with pytest.raises(UnknownSaveFieldError):
            CollabUtils2Save.fromstring('Future: 1')
        with unknown_fields_context(warn=True):
            save = CollabUtils2Save.fromstring('Future: 1')
    assert not recorded and 'Future' not in yaml.safe_load(save.tostring())
    with (
        warnings.catch_warnings(action='error', category=UnknownSaveFieldWarning),
        pytest.raises(UnknownSaveFieldWarning),
        unknown_fields_context(warn=True),
    ):
        CollabUtils2Save.fromstring('Future: 1')
    with pytest.raises(UnknownSaveFieldError):
        CollabUtils2Save.fromstring('Future: 1')


def test_nested_context_restores_the_outer_policy_after_an_error() -> None:
    original = copy_context()
    with unknown_fields_context(warn=True):
        with pytest.raises(UnknownSaveFieldError), unknown_fields_context(warn=False):
            CollabUtils2Save.fromstring('Future: 1')
        with pytest.raises(UnknownSaveFieldError):
            original.run(CollabUtils2Save.fromstring, 'Future: 1')
        with pytest.warns(UnknownSaveFieldWarning):
            CollabUtils2Save.fromstring('Future: 1')
    with pytest.raises(UnknownSaveFieldError):
        CollabUtils2Save.fromstring('Future: 1')


def test_lazy_session_uses_the_context_at_decode_time_including_output() -> None:
    xml = (
        '<Session Level="room" Time="0" Deaths="0" DeathsInCurrentLevel="0">'
        '<Area SID="Map" Future="1"/><OldStats SID="Map"/></Session>'
    )
    data = yaml.safe_dump({'SessionsPerLevel': {'Map': xml}})
    with unknown_fields_context(warn=True):
        save = CollabUtils2Save.fromstring(data)
    pending = save.sessions['Map']
    with pytest.raises(UnknownSaveFieldError) as caught:
        pending.value  # noqa: B018
    assert caught.value.path == "SessionsPerLevel['Map'].Area.@Future"
    with pytest.raises(UnknownSaveFieldError):
        save.tostring()
    with unknown_fields_context(warn=True), pytest.warns(UnknownSaveFieldWarning):
        assert 'Future' not in save.tostring()
    assert not pending.has_value

    with unknown_fields_context(warn=True), pytest.warns(UnknownSaveFieldWarning):
        session = pending.value
    assert pending.value is session
    assert 'Future' not in save.tostring()
    del pending.value
    with pytest.raises(UnknownSaveFieldError):
        pending.value  # noqa: B018


@pytest.mark.parametrize('warn', [False, True])
@pytest.mark.parametrize('data', ['RevealMap: invalid', 'VisitedLobbyPositions: {Map: []}'])
def test_unknown_policy_does_not_relax_known_value_validation(warn: bool, data: str) -> None:
    with unknown_fields_context(warn=warn), pytest.raises(ValueError):
        CollabUtils2Save.fromstring(data)


def test_invalid_context_cannot_enable_discarding_unknown_fields() -> None:
    with pytest.raises(TypeError), unknown_fields_context(warn='error'):  # pyright: ignore[reportArgumentType]
        pytest.fail('Invalid context accepted')


def test_unknown_field_rejection_leaves_the_borrowed_stream_open() -> None:
    with StringIO('Future: 1') as stream:
        with pytest.raises(UnknownSaveFieldError):
            CollabUtils2Save.read(stream)
        assert not stream.closed


def test_known_mod_payloads_are_opaque_strings_not_unknown_fields() -> None:
    data = {
        'ModSessionsPerLevel': {'Map': {'Helper': 'Future: !payload [01, true]'}},
        'ModSessionsPerLevelBinary': {'Map': {'Helper': 'AAEC'}},
        'VisitedLobbyPositions': {'Lobby': 'AAE='},
    }
    save = CollabUtils2Save.fromstring(yaml.safe_dump(data))
    restored = yaml.safe_load(save.tostring())
    for field, value in data.items():
        assert restored[field] == value


@pytest.mark.parametrize(
    ('load', 'data'),
    [
        (CollabUtils2Save.fromstring, 'SpeedBerryPBs: {Map: 170000}'),
        (CommunalHelperSave.fromstring, 'SummitGems: [Pack/Map/room/1]'),
        (EndersBlenderSave.fromstring, 'mapDict_roomStat_firstClear_death: {Map: {room: 2}}'),
    ],
)
def test_yaml_output_does_not_reparse_retained_input(
    load: Callable[[str], CollabUtils2Save | CommunalHelperSave | EndersBlenderSave],
    data: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    save = load(data)

    def unexpected_parse(data: str | bytes) -> None:
        raise AssertionError('Output must use domain values, not parse saved YAML fragments.')

    with monkeypatch.context() as patch:
        patch.setattr(yaml_nodes, 'compose', unexpected_parse)
        encoded = save.tostring()
        assert save.tostring() == encoded
    assert load(encoded).tostring() == encoded


@pytest.mark.parametrize('field', ['VisitedLobbyPositions', 'ModSessionsPerLevel'])
@pytest.mark.parametrize('value', ['null', '~', ''])
def test_yaml_string_payloads_reject_null(field: str, value: str) -> None:
    payload = f'Map: {value}' if field == 'VisitedLobbyPositions' else f'Map: {{Helper: {value}}}'
    with pytest.raises(ValueError, match='non-null'):
        CollabUtils2Save.fromstring(f'{field}: {{{payload}}}')


@pytest.mark.parametrize('value', ['null', '~', ''])
def test_quoted_yaml_strings_remain_strings(value: str) -> None:
    save = CollabUtils2Save.fromstring(f'VisitedLobbyPositions: {{Map: "{value}"}}')
    assert save.visited_lobby_positions == {'Map': value}
    assert CollabUtils2Save.fromstring(save.tostring()).visited_lobby_positions == {'Map': value}


def _load_nil_unknown(kind: str) -> None:
    nil = 'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" xsi:nil="true"'
    extra = 'Future="1"><Future/>'
    if kind == 'SummitGems':
        root = etree.fromstring(MainSave().tostring())
        root.append(etree.fromstring(f'<SummitGems {nil} {extra}</SummitGems>'))
        MainSave.frombytes(etree.tostring(root))
    elif kind == 'RespawnPoint':
        Session.from_xml(
            tree.parse(
                '<Session Level="room" Time="0" Deaths="0" DeathsInCurrentLevel="0">'
                f'<Area SID="Pack/Map"/><RespawnPoint {nil} {extra}</RespawnPoint></Session>'
            ).getroot(),
            path='Save',
        )
    else:
        contents = f'<Modes {nil} {extra}</Modes>'
        LevelProgress.from_xml(
            etree.fromstring(f'<AreaStats SID="Pack/Map">{contents}</AreaStats>'),
            strict=False,
            path='Save',
        )


@pytest.mark.parametrize(
    ('kind', 'path'),
    [
        ('SummitGems', 'SaveData.SummitGems'),
        ('Modes', 'Save.Modes'),
        ('RespawnPoint', 'Save.RespawnPoint'),
    ],
)
def test_nil_nodes_still_enforce_unknown_field_policy(kind: str, path: str) -> None:
    with pytest.raises(UnknownSaveFieldError) as caught:
        _load_nil_unknown(kind)
    assert caught.value.path == f'{path}.@Future'
    with unknown_fields_context(warn=True), pytest.warns(UnknownSaveFieldWarning) as recorded:
        _load_nil_unknown(kind)
    assert [
        item.message.path for item in recorded if isinstance(item.message, UnknownSaveFieldWarning)
    ] == [f'{path}.@Future', f'{path}.Future']
