import asyncio
from copy import deepcopy
from datetime import UTC, date, datetime
from pathlib import Path

import pytest
from sheet_factory import FakeSheet, make_sheet_fields
from terminal_ui import click_button
from textual.app import App
from textual.widgets import Button, Checkbox, Input, Select, Static, TextArea

from berries.game.duration import Duration
from berries.gamebanana import GameBananaSubmission
from pist.records.fields import RECORD_ATTRIBUTES
from pist.records.models import MapRecord
from pist.records.store import RecordSheetLink, RecordStore, RecordSyncState
from pist.records.sync import RecordSyncService
from pist.routes.models import MapRoute
from pist.smartsheet.encoding import encode_record_values
from pist.smartsheet.report import ManualRecordField
from pist.ui.records.controller import RecordEditorController
from pist.ui.records.editor import (
    RECORD_FIELD_ORDER,
    AuthorSelectionScreen,
    DatePickerScreen,
    RecordEditorScreen,
    RecordSaveModeScreen,
)
from pist.ui.records.recovery import RecordAddRecoveryScreen, RecordAddRetryScreen
from pist.ui.records.sync import RecordConflictScreen, RecordOfflineScreen

NOW = datetime(2026, 10, 10, tzinfo=UTC)
CSS = Path(__file__).parents[1] / 'src/pist/ui/styles/maps_browser.tcss'


@pytest.mark.parametrize('size', ((80, 30), (120, 40)))
def test_date_picker_month_buttons_are_visible_and_clickable(size: tuple[int, int]) -> None:
    result: list[str | None] = []

    async def run() -> None:
        app = App[None](css_path=CSS)
        async with app.run_test(size=size) as pilot:
            screen = DatePickerScreen(date(2026, 12, 14))
            await app.push_screen(screen, result.append)
            await pilot.pause()
            header = screen.query_one('#date-picker-header')
            for button_id in ('date-picker-previous', 'date-picker-next'):
                button = screen.query_one(f'#{button_id}', Button)
                assert header.content_region.contains_region(button.region)
            await click_button(pilot, '#date-picker-next')
            await pilot.pause()
            assert str(screen.query_one('#date-picker-month', Static).content) == '2027 年 1 月'
            await click_button(pilot, '#date-picker-previous')
            await pilot.pause()
            assert str(screen.query_one('#date-picker-month', Static).content) == '2026 年 12 月'
            await click_button(pilot, '#date-picker-next')
            await pilot.pause()
            await click_button(pilot, '#date-picker-day-1')
            await pilot.pause()

    asyncio.run(run())
    assert result == ['2027-01-01']


@pytest.mark.parametrize('submitter', ('Submitter', 'Alice'))
def test_author_selection_includes_submitter_with_credits_and_deduplicates(submitter: str) -> None:
    submission = GameBananaSubmission.model_validate(
        {
            'name': 'Example',
            'submitter': submitter,
            'latestUpdateAddedTime': '2026-09-04T12:00:00Z',
            'credits': [{'groupName': 'Creator', 'authors': [{'name': 'Alice', 'role': 'Mapper'}]}],
        }
    )
    result: list[tuple[str, ...] | None] = []

    async def run() -> None:
        app = App[None](css_path=CSS)
        async with app.run_test(size=(120, 40)) as pilot:
            screen = AuthorSelectionScreen(submission)
            await app.push_screen(screen, result.append)
            await pilot.pause()
            assert len(screen.query(Checkbox)) == 2
            assert all(not item.value for item in screen.query(Checkbox))
            assert '[Creator]' in str(screen.query_one('#record-author-0', Checkbox).label)
            assert '[Mapper]' in str(screen.query_one('#record-author-0', Checkbox).label)
            assert '[提交者]' in str(screen.query_one('#record-author-1', Checkbox).label)
            assert submitter in str(screen.query_one('#record-author-1', Checkbox).label)
            await pilot.click('#record-author-0')
            await pilot.click('#record-author-1')
            await click_button(pilot, '#author-select-save')
            await pilot.pause()

    asyncio.run(run())
    assert result == [tuple(dict.fromkeys(('Alice', submitter)))]


@pytest.mark.parametrize('submitter', ('', ' '))
@pytest.mark.parametrize('has_credits', (False, True))
def test_author_selection_omits_blank_submitter(submitter: str, has_credits: bool) -> None:
    submission = GameBananaSubmission.model_validate(
        {
            'name': 'Example',
            'submitter': submitter,
            'latestUpdateAddedTime': '2026-09-04T12:00:00Z',
            'credits': [{'groupName': 'Creator', 'authors': [{'name': 'Alice'}]}]
            if has_credits
            else [],
        }
    )

    async def run() -> None:
        app = App[None](css_path=CSS)
        async with app.run_test(size=(120, 40)) as pilot:
            screen = AuthorSelectionScreen(submission)
            await app.push_screen(screen)
            await pilot.pause()
            assert len(screen.query(Checkbox)) == int(has_credits)

    asyncio.run(run())


@pytest.mark.parametrize('path', ('Maps/Other/Map.bin', 'maps/Example/Map.bin'))
def test_route_notification_for_other_map_does_not_change_count(
    record: MapRecord, path: str
) -> None:
    results: list[MapRecord | None] = []

    async def run() -> None:
        app = App[None](css_path=CSS)
        current = record.model_copy(update={'map_file': 'Maps/Example/Map.bin', 'n_main_rooms': 2})
        async with app.run_test(size=(120, 40)) as pilot:
            screen = RecordEditorScreen(current)
            app.push_screen(screen, results.append)
            await pilot.pause()
            screen.post_message(
                RecordEditorScreen.RouteSaved(MapRoute(map_file=path, rooms=('a',)))
            )
            await pilot.pause()
            control = screen.query_one(
                f'#record-manual-{RECORD_FIELD_ORDER.index("主房间数")}', Input
            )
            assert control.value == '2'
            await click_button(pilot, '#record-confirm-save')
            await pilot.pause()

    asyncio.run(run())
    assert len(results) == 1 and results[0] is not None and results[0].n_main_rooms == 2


def test_map_browser_styles_keep_all_editor_fields_inside_grid(record: MapRecord) -> None:
    class BrowserStyleApp(App[None]):
        CSS_PATH = CSS

    async def run() -> None:
        app = BrowserStyleApp()
        async with app.run_test(size=(200, 55)) as pilot:
            screen = RecordEditorScreen(
                record,
                reference=('简介', 'Map description ' * 40),
                author_source='Author',
                edit_route=lambda: None,
            )
            await app.push_screen(screen)
            await pilot.pause()
            grid = screen.query_one('#record-fields')
            for child in grid.children:
                assert child.region.bottom <= grid.region.bottom
            for title in RECORD_FIELD_ORDER:
                control = screen.query_one(f'#record-manual-{RECORD_FIELD_ORDER.index(title)}')
                assert control.region.height == 1
            assert screen.query_one('#record-video-url').region.bottom <= grid.region.bottom

    asyncio.run(run())


def test_one_line_text_scrolls_with_cursor_without_scrollbars(record: MapRecord) -> None:
    async def run() -> None:
        app = App[None]()
        async with app.run_test(size=(120, 40)) as pilot:
            screen = RecordEditorScreen(record.model_copy(update={'notes': '长备注' * 80}))
            await app.push_screen(screen)
            await pilot.pause()
            control = screen.query_one(f'#record-manual-{RECORD_FIELD_ORDER.index("备注")}', Input)
            control.focus()
            await pilot.press('end')
            await pilot.pause()
            assert control.scroll_x > 0
            assert not control.show_horizontal_scrollbar
            assert not control.show_vertical_scrollbar
            assert control.region.height == 1
            await pilot.press('home')
            await pilot.pause()
            assert control.scroll_x == 0
            assert control.value == '长备注' * 80

    asyncio.run(run())


def test_sid_stays_one_line_and_read_only_with_cursor_navigation(record: MapRecord) -> None:
    sid = 'Coolors/Merging Madness/' + 'Long map name ' * 30

    async def run() -> None:
        app = App[None]()
        async with app.run_test(size=(120, 40)) as pilot:
            screen = RecordEditorScreen(record.model_copy(update={'sid': sid}))
            await app.push_screen(screen)
            await pilot.pause()
            control = screen.query_one('#record-sid', Input)
            assert control.region.height == 1
            control.focus()
            await pilot.press('end')
            await pilot.pause()
            assert control.scroll_x > 0
            await pilot.press('x', 'backspace', 'delete', 'ctrl+shift+a', 'ctrl+x')
            assert app.clipboard == sid
            await pilot.press('ctrl+v', 'home')
            await pilot.pause()
            assert control.value == sid
            assert control.scroll_x == 0
            assert control.region.height == 1
            assert not control.show_horizontal_scrollbar

    asyncio.run(run())


@pytest.mark.parametrize(
    ('edited', 'expected'),
    [(None, ('a,b', '特殊')), ('"a,b", 新标签, 新标签', ('a,b', '新标签')), ('', ())],
)
def test_tags_use_one_line_input_and_preserve_individual_values(
    record: MapRecord, edited: str | None, expected: tuple[str, ...]
) -> None:
    results: list[MapRecord | None] = []

    async def run() -> None:
        app = App[None]()
        async with app.run_test(size=(120, 40)) as pilot:
            screen = RecordEditorScreen(record.model_copy(update={'tags': ('a,b', '特殊')}))
            app.push_screen(screen, results.append)
            await pilot.pause()
            control = screen.query_one(f'#record-manual-{RECORD_FIELD_ORDER.index("标签")}', Input)
            assert control.value == '"a,b",特殊'
            if edited is not None:
                control.value = edited
            await click_button(pilot, '#record-confirm-save')
            await pilot.pause()

    asyncio.run(run())
    assert len(results) == 1 and results[0] is not None and results[0].tags == expected


@pytest.mark.parametrize('size', ((80, 24), (120, 40), (180, 60)))
@pytest.mark.parametrize('extra', ('none', 'author', 'route', 'both'))
def test_editor_labels_and_order_are_independent_of_remote_column_order(
    record: MapRecord, size: tuple[int, int], extra: str
) -> None:
    remote_fields = tuple(
        ManualRecordField(title, 1) for title in reversed(RECORD_ATTRIBUTES) if title != '作者'
    )

    async def run() -> None:
        app = App[None]()
        async with app.run_test(size=size) as pilot:
            screen = RecordEditorScreen(
                record,
                manual_fields=remote_fields,
                author_source='Author' if extra in ('author', 'both') else None,
                edit_route=(lambda: None) if extra in ('route', 'both') else None,
            )
            await app.push_screen(screen)
            await pilot.pause()
            labels = list(screen.query('.record-field-label').results(Static))
            expected = (
                [
                    'Mod 名',
                    'Mod 元数据名',
                    '地图名',
                    '作者',
                    'SID',
                    '合集标签',
                    '更新时间',
                    'Mod 链接',
                ]
                + (['作者来源'] if extra in ('author', 'both') else [])
                + [
                    '存档编号',
                    '存档通关参考',
                    '起始日期',
                    '结束日期',
                    '用时',
                    '死亡数',
                    '红草莓数',
                    '月莓数',
                    '磁带',
                    '水晶之心',
                    '主房间数',
                    '状态',
                ]
                + (['路线'] if extra in ('route', 'both') else [])
                + [
                    'SL 使用',
                    '视频链接',
                    '体感难度',
                    '难度子阶',
                    '标注难度',
                    '难度子阶',
                    '评分',
                    '标签',
                    '备注',
                ]
            )
            sections = list(screen.query('.record-section-title').results(Static))
            assert [str(section.content) for section in sections] == [
                '地图信息',
                '初见记录',
                '评价与备注',
            ]
            assert all(section.content_region.height == 1 for section in sections)
            assert [str(label.content) for label in labels] == expected
            assert set(RECORD_FIELD_ORDER) == set(RECORD_ATTRIBUTES) - {'更新时间', '编号'}
            assert all(label.region.height == 1 for label in labels)
            assert all(control.styles.margin == (0, 0, 0, 0) for control in screen.query(Input))
            for control in screen.query('.record-list-control').results(TextArea):
                assert control.region.height == 1
                assert control.styles.margin == (0, 0, 0, 0)
                assert control.styles.padding == (0, 0, 0, 0)
                assert control.content_region == control.region
                control.focus()
                await pilot.pause()
                assert control.content_region == control.region
            grid = screen.query_one('#record-fields')
            assert grid.has_class('record-fields-narrow') is (size[0] < 120)
            # Text controls still refer to protocol titles, not the display labels.
            assert (
                screen.query_one(
                    f'#record-manual-{RECORD_FIELD_ORDER.index("Mod元数据名")}', Input
                ).value
                == 'Example'
            )
            if size[0] >= 120:
                for difficulty, tier in (('体感难度', '难度子阶'), ('标注难度', '标注难度子阶')):
                    controls = [
                        screen.query_one(f'#record-manual-{RECORD_FIELD_ORDER.index(title)}')
                        for title in (difficulty, tier)
                    ]
                    assert controls[0].region.y == controls[1].region.y

    asyncio.run(run())


@pytest.fixture
def record() -> MapRecord:
    return MapRecord(
        created_at=NOW,
        map_name='Map',
        mod_metadata_name='Example',
        map_file='Maps/Map.bin',
        save_slot=0,
        time_played=Duration.from_dotnet_ticks(600000000),
        status='进行中',
        notes='A',
    )


def editor(record: MapRecord, fields: tuple[ManualRecordField, ...]) -> RecordEditorScreen:
    return RecordEditorScreen(record, manual_fields=fields)


@pytest.mark.parametrize('initial', ['', 'Map'])
def test_editor_saves_an_empty_map_name_as_text(
    tmp_path: Path, record: MapRecord, initial: str
) -> None:
    results: list[MapRecord | None] = []

    async def run() -> None:
        app = App[None]()
        async with app.run_test(size=(120, 40)) as pilot:
            screen = RecordEditorScreen(record.model_copy(update={'map_name': initial}))
            await app.push_screen(screen, results.append)
            await pilot.pause()
            control = screen.query_one(
                f'#record-manual-{RECORD_FIELD_ORDER.index("地图名")}', Input
            )
            assert control.value == initial
            if initial:
                control.value = ''
            await click_button(pilot, '#record-confirm-save')
            await pilot.pause()

    asyncio.run(run())
    (saved,) = results
    assert saved is not None
    store = RecordStore(tmp_path / 'records.sqlite3')
    assert store.load(store.save(saved)).map_name == ''


@pytest.mark.parametrize('choice', ('bind', 'retry', 'cancel', 'local', 'cancel-retry'))
@pytest.mark.parametrize('size', ((120, 40), (80, 24)))
def test_uncertain_add_recovery_requires_explicit_choice_and_preserves_protection_on_cancel(
    tmp_path: Path, record: MapRecord, choice: str, size: tuple[int, int]
) -> None:
    store = RecordStore(tmp_path / 'records.sqlite3')
    client = FakeSheet()
    service = RecordSyncService(store, client, 'source')
    client.write_error = True
    saved = asyncio.run(service.save(record, asyncio.run(service.check(record)))).record
    client.write_error = False
    assert saved.local_id is not None
    if choice == 'bind':
        client.rows['candidate'] = encode_record_values(saved, client.fields)

    async def run() -> None:
        assert saved.local_id is not None
        app = App[None](css_path=CSS)
        controller = RecordEditorController(
            app, store, client=client, source='source', manual_fields=()
        )
        async with app.run_test(size=size) as pilot:
            worker = app.run_worker(controller.sync_record(saved))
            await pilot.pause()
            assert isinstance(app.screen, RecordAddRecoveryScreen)
            assert app.screen.query_one('#record-add-bind', Button).disabled
            assert app.screen.query_one('#record-add-target', Select).value is Select.NULL
            if choice == 'bind':
                assert app.screen.query_one('#record-add-retry', Button).disabled
                target = app.screen.query_one('#record-add-target', Select)
                target.scroll_visible(immediate=True)
                await pilot.pause()
                for _ in range(10):
                    if app.focused is target:
                        break
                    await pilot.press('tab')
                assert app.focused is target
                await pilot.press('space', 'end', 'enter')
                await pilot.pause()
                assert target.value == 'candidate'
                await click_button(pilot, '#record-add-bind')
            elif choice in ('retry', 'cancel-retry'):
                await click_button(pilot, '#record-add-retry')
                await pilot.pause()
                assert isinstance(app.screen, RecordAddRetryScreen)
                assert store.sheet_add_attempts(saved.local_id)
                if choice == 'retry':
                    await click_button(pilot, '#record-add-retry-confirmed')
                else:
                    await pilot.press('escape')
                    await pilot.pause()
                    assert isinstance(app.screen, RecordAddRecoveryScreen)
                    await pilot.press('escape')
            else:
                await click_button(pilot, f'#record-add-{choice}')
            result = await asyncio.wait_for(worker.wait(), timeout=5)
            if choice == 'bind':
                assert result is True
                assert store.sheet_links(saved.local_id)[0].record_id == 'candidate'
                assert store.sheet_links(saved.local_id)[0].confirmed_values is not None
            elif choice == 'retry':
                assert result is True
                assert store.sheet_links(saved.local_id)
            else:
                assert result is False

    asyncio.run(run())
    assert bool(store.sheet_add_attempts(saved.local_id)) == (
        choice in ('cancel', 'local', 'cancel-retry')
    )
    assert len(client.writes) == (2 if choice == 'retry' else 1)


@pytest.mark.parametrize('bind', (False, True))
def test_editing_resumes_normal_conflict_and_save_flow_after_recovery(
    tmp_path: Path, record: MapRecord, bind: bool
) -> None:
    store = RecordStore(tmp_path / 'records.sqlite3')
    client = FakeSheet()
    service = RecordSyncService(store, client, 'source')
    client.write_error = True
    saved = asyncio.run(service.save(record, asyncio.run(service.check(record)))).record
    client.write_error = False
    if bind:
        client.rows['candidate'] = encode_record_values(saved, client.fields)
        client.rows['candidate']['备注'] = [{'text': 'Remote change'}]

    async def run() -> None:
        app = App[None](css_path=CSS)
        controller = RecordEditorController(
            app, store, client=client, source='source', manual_fields=()
        )
        async with app.run_test(size=(120, 40)) as pilot:
            worker = app.run_worker(controller.edit(saved, editor))
            await pilot.pause()
            await click_button(pilot, '#record-save-update')
            await pilot.pause()
            assert isinstance(app.screen, RecordEditorScreen)
            await click_button(pilot, '#record-confirm-save')
            await pilot.pause()
            assert isinstance(app.screen, RecordAddRecoveryScreen)
            if bind:
                app.screen.query_one('#record-add-target', Select).value = 'candidate'
                await pilot.pause()
                await click_button(pilot, '#record-add-bind')
                await pilot.pause()
                assert isinstance(app.screen, RecordConflictScreen)
                await click_button(pilot, '#record-conflict-local')
            else:
                await click_button(pilot, '#record-add-retry')
                await pilot.pause()
                await click_button(pilot, '#record-add-retry-confirmed')
            await pilot.pause()
            await asyncio.wait_for(worker.wait(), timeout=5)
            await asyncio.wait_for(controller.background_sync.wait(), timeout=5)

    asyncio.run(run())
    assert saved.local_id is not None
    assert store.sync_state(saved.local_id) is RecordSyncState.SYNCED
    assert store.sheet_add_attempts(saved.local_id) == ()
    assert [id_ for id_, _ in client.writes] == ([None, 'candidate'] if bind else [None, None])


@pytest.mark.parametrize('sync', (False, True))
def test_storage_failure_is_visible_without_writing_remote_or_crashing_worker(
    tmp_path: Path, record: MapRecord, monkeypatch: pytest.MonkeyPatch, sync: bool
) -> None:
    store = RecordStore(tmp_path / 'records.sqlite3')
    with store.connect() as conn:
        conn.execute(
            """CREATE TRIGGER reject_record_insert BEFORE INSERT ON records BEGIN
            SELECT RAISE(ABORT, 'simulated storage failure'); END"""
        )
    client = FakeSheet()
    messages: list[tuple[str, str]] = []

    async def run() -> None:
        app = App[None](css_path=CSS)

        def notify(message: str, *, severity: str = 'information', **kwargs: object) -> None:
            messages.append((message, severity))

        monkeypatch.setattr(app, 'notify', notify)
        controller = RecordEditorController(
            app,
            store,
            client=client if sync else None,
            source='source' if sync else None,
            manual_fields=(),
        )
        async with app.run_test(size=(120, 40)) as pilot:
            worker = app.run_worker(controller.edit(record, editor))
            await pilot.pause()
            assert isinstance(app.screen, RecordEditorScreen)
            await click_button(pilot, '#record-confirm-save')
            await asyncio.wait_for(worker.wait(), timeout=5)
            assert not isinstance(app.screen, RecordOfflineScreen)
        assert not controller.allow_offline

    asyncio.run(run())
    assert messages and messages[-1][1] == 'error'
    assert 'simulated storage failure' in messages[-1][0]
    assert client.writes == []
    assert store.matching_ids(record) == ()


@pytest.mark.parametrize('choice', ('add', 'update', 'cancel'))
def test_cross_slot_save_adds_by_default_or_explicitly_overwrites_without_accumulating(
    tmp_path: Path, record: MapRecord, choice: str
) -> None:
    store = RecordStore(tmp_path / 'records.sqlite3')
    saved = store.load(store.save(record.model_copy(update={'deaths': 2})))
    current = record.model_copy(
        update={
            'save_slot': 1,
            'time_played': Duration.from_dotnet_ticks(1200000000),
            'deaths': 3,
            'notes': 'new experience',
        }
    )

    async def run() -> None:
        app = App[None](css_path=CSS)
        controller = RecordEditorController(app, store, client=None, source=None, manual_fields=())
        async with app.run_test(size=(120, 40)) as pilot:
            app.run_worker(controller.edit(current, editor))
            await pilot.pause()
            assert isinstance(app.screen, RecordSaveModeScreen)
            if choice == 'update':
                app.screen.query_one('#record-save-target', Select).value = saved.local_id
                await pilot.pause()
            await click_button(pilot, f'#record-save-{choice}')
            await pilot.pause()
            if choice == 'cancel':
                assert store.matching_ids(record) == (saved.local_id,)
                assert store.load(1) == saved
                return
            assert isinstance(app.screen, RecordEditorScreen)
            await click_button(pilot, '#record-confirm-save')
            await pilot.pause()

        latest = store.load(1 if choice == 'update' else 2)
        assert latest.save_slot == 1
        assert latest.time_played == Duration.from_dotnet_ticks(1200000000)
        assert latest.deaths == 3
        if choice == 'update':
            assert latest.record_number == saved.record_number
            assert latest.notes == saved.notes
            assert store.matching_ids(record) == (1,)
        else:
            assert latest.record_number != saved.record_number
            assert latest.notes == current.notes
            assert store.load(1) == saved
            assert store.matching_ids(record) == (1, 2)

    asyncio.run(run())


def test_offline_consent_is_reused_only_within_current_controller(
    tmp_path: Path, record: MapRecord
) -> None:
    store = RecordStore(tmp_path / 'records.sqlite3')
    client = FakeSheet()
    client.read_error = True

    async def run() -> None:
        app = App[None](css_path=CSS)
        controller = RecordEditorController(
            app, store, client=client, source='source', manual_fields=()
        )
        async with app.run_test(size=(120, 40)) as pilot:
            app.run_worker(controller.edit(record, editor))
            await pilot.pause()
            assert isinstance(app.screen, RecordEditorScreen)
            assert client.reads == 0
            await click_button(pilot, '#record-confirm-save')
            await pilot.pause()
            assert isinstance(app.screen, RecordOfflineScreen)
            await click_button(pilot, '#record-offline-local')
            await pilot.pause()
            assert store.sync_state(1) is RecordSyncState.PENDING
            assert controller.allow_offline
            other = record.model_copy(update={'map_file': 'Maps/Other.bin', 'map_name': 'Other'})
            app.run_worker(controller.edit(other, editor))
            await pilot.pause()
            assert isinstance(app.screen, RecordEditorScreen)
            await click_button(pilot, '#record-confirm-save')
            await pilot.pause()
            new_controller = RecordEditorController(
                app, store, client=client, source='source', manual_fields=()
            )
            assert not new_controller.allow_offline
        assert len(store.matching_ids(other)) == 1

    asyncio.run(run())
    assert client.writes == []


@pytest.mark.parametrize('choice', ('local', 'remote', 'only-local', 'cancel'))
def test_default_sync_rechecks_remote_changes_and_obeys_choice(
    tmp_path: Path, record: MapRecord, choice: str
) -> None:
    store = RecordStore(tmp_path / 'records.sqlite3')
    client = FakeSheet()
    saved = store.load(store.save(record))
    assert saved.local_id is not None
    values = encode_record_values(saved, client.fields)
    client.rows['target'] = deepcopy(values)
    store.confirm_sheet_record(
        RecordSheetLink(
            local_id=saved.local_id, file_id='file', sheet_id='main', record_id='target'
        ),
        values,
        submitted=saved,
        confirmed_at=NOW,
    )

    async def run() -> None:
        app = App[None](css_path=CSS)
        controller = RecordEditorController(
            app, store, client=client, source='source', manual_fields=()
        )
        async with app.run_test(size=(120, 40)) as pilot:
            app.run_worker(controller.edit(record, editor))
            await pilot.pause()
            assert isinstance(app.screen, RecordSaveModeScreen)
            await click_button(pilot, '#record-save-update')
            await pilot.pause()
            assert isinstance(app.screen, RecordEditorScreen)
            client.rows['target']['备注'] = [{'text': 'remote change'}]
            app.screen.query_one('#record-video-url', Input).value = 'https://example.com/video'
            await click_button(pilot, '#record-confirm-save')
            await pilot.pause()
            assert isinstance(app.screen, RecordConflictScreen)
            assert client.writes == []
            assert store.load(1).video_url == 'https://example.com/video'
            assert store.sync_state(1) is RecordSyncState.PENDING
            assert store.sheet_links(1)[0].confirmed_values == values
            await click_button(pilot, f'#record-conflict-{choice}')
            await pilot.pause()
            if choice in {'local', 'remote'}:
                assert len(client.writes) == (1 if choice == 'local' else 0)
                latest = store.load(1)
                assert latest.video_url == (
                    'https://example.com/video' if choice == 'local' else None
                )
                assert latest.notes == ('A' if choice == 'local' else 'remote change')
                assert store.sync_state(1) is RecordSyncState.SYNCED
            elif choice == 'only-local':
                assert store.load(1).video_url == 'https://example.com/video'
                assert store.sync_state(1) is RecordSyncState.PENDING
                assert store.sheet_links(1)[0].confirmed_values == values
                assert client.rows['target']['备注'] == [{'text': 'remote change'}]
                assert client.writes == []
            else:
                assert store.load(1).video_url == 'https://example.com/video'
                assert store.sync_state(1) is RecordSyncState.PENDING
                assert client.writes == []

    asyncio.run(run())


@pytest.mark.parametrize('button', ('record-offline-local', 'record-offline-cancel'))
def test_schema_failure_permits_local_save_but_never_remote_write(
    tmp_path: Path, record: MapRecord, button: str
) -> None:
    store = RecordStore(tmp_path / 'records.sqlite3')
    client = FakeSheet()
    client.fields = make_sheet_fields(('地图名', 1))

    async def run() -> None:
        app = App[None](css_path=CSS)
        controller = RecordEditorController(
            app, store, client=client, source='source', manual_fields=()
        )
        async with app.run_test(size=(120, 40)) as pilot:
            worker = app.run_worker(controller.edit(record, editor))
            await pilot.pause()
            assert isinstance(app.screen, RecordEditorScreen)
            assert client.reads == 0
            await click_button(pilot, '#record-confirm-save')
            await asyncio.wait_for(worker.wait(), timeout=5)
            await pilot.pause()
            assert isinstance(app.screen, RecordOfflineScreen)
            await click_button(pilot, f'#{button}')
            await pilot.pause()
            assert store.sync_state(1) is RecordSyncState.PENDING
            assert not controller.allow_offline

    asyncio.run(run())
    assert len(store.matching_ids(record)) == 1
    assert client.writes == []


def test_existing_conflict_is_deferred_until_save_and_keeps_local_changes_without_baseline_update(
    tmp_path: Path, record: MapRecord
) -> None:
    store = RecordStore(tmp_path / 'records.sqlite3')
    client = FakeSheet()
    saved = store.load(store.save(record))
    assert saved.local_id is not None
    baseline = encode_record_values(saved, client.fields)
    store.confirm_sheet_record(
        RecordSheetLink(
            local_id=saved.local_id, file_id='file', sheet_id='main', record_id='target'
        ),
        baseline,
        submitted=saved,
        confirmed_at=NOW,
    )
    client.rows['target'] = {**baseline, '备注': [{'text': 'remote change'}]}

    async def run() -> None:
        app = App[None](css_path=CSS)
        controller = RecordEditorController(
            app, store, client=client, source='source', manual_fields=()
        )
        async with app.run_test(size=(120, 40)) as pilot:
            app.run_worker(controller.edit(record, editor))
            await pilot.pause()
            await click_button(pilot, '#record-save-update')
            await pilot.pause()
            assert isinstance(app.screen, RecordEditorScreen)
            assert client.reads == 0
            app.screen.query_one('#record-video-url', Input).value = 'https://example.com/video'
            await click_button(pilot, '#record-confirm-save')
            await pilot.pause()
            assert isinstance(app.screen, RecordConflictScreen)
            await click_button(pilot, '#record-conflict-only-local')
            await pilot.pause()
        assert store.load(1).video_url == 'https://example.com/video'
        assert store.sync_state(1) is RecordSyncState.PENDING
        assert store.sheet_links(1)[0].confirmed_values == baseline
        assert not controller.allow_offline

    asyncio.run(run())
    assert client.writes == []


@pytest.mark.parametrize('failure', (False, True))
def test_new_record_defaults_to_sync_and_keeps_failed_submission_pending(
    tmp_path: Path, record: MapRecord, failure: bool
) -> None:
    store = RecordStore(tmp_path / 'records.sqlite3')
    client = FakeSheet()
    client.write_error = failure

    async def run() -> None:
        app = App[None](css_path=CSS)
        controller = RecordEditorController(
            app, store, client=client, source='source', manual_fields=()
        )
        async with app.run_test(size=(120, 40)) as pilot:
            app.run_worker(controller.edit(record, editor))
            await pilot.pause()
            assert isinstance(app.screen, RecordEditorScreen)
            await click_button(pilot, '#record-confirm-save')
            await pilot.pause()
            assert len(client.writes) == 1 and client.writes[0][0] is None
            assert store.load(1).record_number == 1
            assert store.sync_state(1) is (
                RecordSyncState.PENDING if failure else RecordSyncState.SYNCED
            )

    asyncio.run(run())
