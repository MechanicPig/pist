"""Small synthetic Smart Sheet schema factory for Pist's offline tests."""

import sqlite3
from copy import deepcopy

from pist.smartsheet.models import (
    FieldsResult,
    MainSheetSnapshot,
    SmartSheetField,
    SmartSheetRecord,
)
lazy from berries.pydantic_types import JsonObject
lazy from pist.records.store import RecordStore
lazy from pist.smartsheet.models import RecordWrite


def observed_sheet_rows(store: RecordStore, record_id: int) -> list[sqlite3.Row]:
    with store.connect() as conn:
        conn.row_factory = sqlite3.Row
        return conn.execute(
            'SELECT * FROM record_sheet_snapshots WHERE local_id = ? ORDER BY file_id, sheet_id',
            (record_id,),
        ).fetchall()


def make_sheet_fields(*items: tuple[str, int]) -> FieldsResult:
    return FieldsResult(
        fields=[
            SmartSheetField.model_validate(
                {'fieldID': f'f{i}', 'fieldTitle': title, 'fieldType': type_}
            )
            for i, (title, type_) in enumerate(items)
        ]
    )


class FakeSheet:
    def __init__(self) -> None:
        self.fields = make_sheet_fields(
            ('地图名', 1), ('Mod元数据名', 1), ('状态', 17), ('备注', 1), ('死亡数', 2)
        )
        self.rows: dict[str, JsonObject] = {}
        self.writes: list[tuple[str | None, JsonObject]] = []
        self.reads = 0
        self.read_selections: list[tuple[str, ...] | None] = []
        self.update_batches: list[tuple[RecordWrite, ...]] = []
        self.read_error = False
        self.write_error = False
        self.response_error = False
        self.field_reads = 0

    async def read_fields(self, file_id: str, sheet_id: str) -> FieldsResult:
        assert (file_id, sheet_id) == ('file', 'main')
        self.field_reads += 1
        if self.read_error:
            raise OSError('offline')
        return self.fields.model_copy(deep=True)

    async def read_main_sheet(
        self, source: str, *, record_ids: tuple[str, ...] | None = None
    ) -> MainSheetSnapshot:
        self.reads += 1
        self.read_selections.append(record_ids)
        assert source == 'source'
        if self.read_error:
            raise OSError('offline')
        return MainSheetSnapshot(
            file_id='file',
            sheet_id='main',
            fields=self.fields.model_copy(deep=True),
            records=tuple(
                SmartSheetRecord.model_validate({'recordID': id_, 'values': deepcopy(values)})
                for id_, values in self.rows.items()
                if record_ids is None or id_ in record_ids
            ),
        )

    async def write_record(
        self, snapshot: MainSheetSnapshot, values: JsonObject, *, record_id: str | None
    ) -> SmartSheetRecord:
        assert (snapshot.file_id, snapshot.sheet_id) == ('file', 'main')
        self.writes.append((record_id, deepcopy(values)))
        if self.write_error:
            raise OSError('write failed')
        target = record_id or 'created'
        self.rows.setdefault(target, {}).update(deepcopy(values))
        returned = {} if self.response_error else deepcopy(self.rows[target])
        return SmartSheetRecord(record_id=target, values=returned)

    async def update_records(
        self, snapshot: MainSheetSnapshot, records: tuple[RecordWrite, ...]
    ) -> tuple[SmartSheetRecord, ...]:
        self.update_batches.append(records)
        returned = []
        for record in records:
            assert record.record_id is not None
            returned.append(
                await self.write_record(snapshot, record.values, record_id=record.record_id)
            )
        return tuple(returned)
