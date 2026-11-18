"""Asynchronous Tencent Docs Smart Sheet API client."""

import asyncio
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from types import TracebackType
from typing import Self
from urllib.parse import urlparse

from aiohttp import ClientResponse, ClientSession, ClientTimeout, TCPConnector
from pydantic import BaseModel

from pist.credentials.store import CredentialStore
from pist.timing import annotate, count_request, timed_async

from . import models

API_BASE_URL = 'https://docs.qq.com/openapi/smartbook/v2/'
DRIVE_API_URL = 'https://docs.qq.com/openapi/drive/v2/util/converter'
REQUEST_TIMEOUT = ClientTimeout(total=20)
# Record editing commonly leaves the workflow idle between submissions.
CONNECTION_KEEPALIVE_SECONDS = 300
DNS_CACHE_TTL_SECONDS = 300
RECORD_PAGE_SIZE = models.MAX_PAGE_SIZE
FIELD_PAGE_SIZE = models.MAX_PAGE_SIZE
VIEW_PAGE_SIZE = models.MAX_PAGE_SIZE
# https://docs.qq.com/open/document/app/openapi/v2/file/util/converter.html
ENCODED_ID_TO_FILE_ID = 2


def extract_file_id(source: str) -> str:
    """Return a file ID from a Smart Sheet URL or accept a raw file ID."""
    parsed = urlparse(source)
    if parsed.scheme and parsed.netloc:
        file_id = parsed.path.rstrip('/').split('/')[-1]
    else:
        file_id = source
    if not file_id:
        raise ValueError('A Smart Sheet URL or file ID is required.')
    return file_id


class TencentSmartSheetClient:
    def __init__(self, store: CredentialStore) -> None:
        self._store = store
        self._shared_session: ClientSession | None = None
        self._reuse_session = False
        self._session_lock = asyncio.Lock()
        self._targets: dict[str, tuple[str, str]] = {}

    async def __aenter__(self) -> Self:
        """Reuse connections and pin resolved table identities within one workflow."""
        if self._reuse_session:
            raise RuntimeError('表格客户端不能重复进入会话。')
        self._reuse_session = True
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        """Release workflow connections and forget resolved table identities."""
        try:
            if self._shared_session is not None:
                await self._shared_session.close()
        finally:
            self._shared_session = None
            self._reuse_session = False
            self._targets.clear()

    @asynccontextmanager
    async def _session_scope(self) -> AsyncGenerator[ClientSession]:
        if not self._reuse_session:
            async with await self._session() as session:
                yield session
            return
        async with self._session_lock:
            if self._shared_session is None:
                self._shared_session = await self._session()
        yield self._shared_session

    async def _main_target(self, session: ClientSession, source: str) -> tuple[str, str]:
        """Resolve the main table once per workflow; never cache its schema or cells."""
        key = extract_file_id(source)
        if self._reuse_session and key in self._targets:
            return self._targets[key]
        file_id = await self._resolve_file_id(session, key)
        sheets = await self._get_sheets(session, file_id)
        matches = [sheet for sheet in sheets if sheet.title == models.MAIN_TABLE_TITLE]
        if len(matches) != 1:
            raise ValueError('表格必须恰好包含一个主表。')
        target = file_id, matches[0].sheet_id
        if self._reuse_session:
            self._targets[key] = target
        return target

    async def read_main_sheet(
        self, source: str, *, record_ids: tuple[str, ...] | None = None
    ) -> models.MainSheetSnapshot:
        """Read live schema and all rows, selected IDs, or schema alone for an empty tuple.

        Missing requested rows remain absent, so callers can detect deletion. Empty
        selections never issue a record request or become an unfiltered query.
        """
        if record_ids is not None and (
            any(not id_ for id_ in record_ids) or len(set(record_ids)) != len(record_ids)
        ):
            raise ValueError('记录 ID 必须非空且不重复。')
        async with self._session_scope() as session:
            file_id, sheet_id = await self._main_target(session, source)
            endpoint = f'files/{file_id}/sheets/{sheet_id}'
            try:
                fields, records = await asyncio.gather(
                    self._post_operation(
                        session,
                        endpoint,
                        models.SmartSheetOperation.GET_FIELDS,
                        models.PageOptions(offset=0, limit=FIELD_PAGE_SIZE),
                        models.FieldsResult,
                    ),
                    self._all_records(session, endpoint, record_ids=record_ids),
                )
            except BaseException:
                # Forget a possibly deleted/replaced target, but never retry a request here.
                self._targets.pop(extract_file_id(source), None)  # pyright: ignore[reportUnusedCallResult]
                raise
        if fields.total is not None and fields.total > len(fields.fields):
            raise ValueError('主表字段超过本次读取范围，不能安全核对。')
        return models.MainSheetSnapshot(
            file_id=file_id,
            sheet_id=sheet_id,
            fields=fields,
            records=tuple(records.records),
        )

    async def read_fields(self, file_id: str, sheet_id: str) -> models.FieldsResult:
        """Refresh only the exact table's live schema, without reading any records."""
        async with self._session_scope() as session:
            fields = await self._post_operation(
                session,
                f'files/{file_id}/sheets/{sheet_id}',
                models.SmartSheetOperation.GET_FIELDS,
                models.PageOptions(offset=0, limit=FIELD_PAGE_SIZE),
                models.FieldsResult,
            )
        if fields.total is not None and fields.total > len(fields.fields):
            raise ValueError('主表字段超过本次读取范围，不能安全核对。')
        return fields

    async def write_record(
        self,
        snapshot: models.MainSheetSnapshot,
        values: models.JsonObject,
        *,
        record_id: str | None,
    ) -> models.SmartSheetRecord:
        """Write one explicit row, or create one, without matching by map name.

        The caller owns reconciliation and must recheck before calling this method.
        Writes are never retried automatically, including ambiguous network failures.
        """
        async with self._session_scope() as session:
            result = await self._post_operation(
                session,
                f'files/{snapshot.file_id}/sheets/{snapshot.sheet_id}',
                models.SmartSheetOperation.ADD_RECORDS
                if record_id is None
                else models.SmartSheetOperation.UPDATE_RECORDS,
                models.RecordWriteOptions(
                    records=(models.RecordWrite(record_id=record_id, values=values),)
                ),
                models.RecordsResult,
            )
        if len(result.records) != 1 or not result.records[0].record_id:
            raise RuntimeError('表格可能已写入，但未返回唯一记录 ID；请核对后再尝试。')
        returned = result.records[0]
        if record_id is not None and returned.record_id != record_id:
            raise RuntimeError('表格写入返回了不同的记录 ID，不能确认同步成功。')
        return returned

    async def _session(self) -> ClientSession:
        """Create a credentialed session that the caller must close."""
        credentials = await self._store.load_credentials()
        return ClientSession(
            base_url=API_BASE_URL,
            connector=TCPConnector(
                keepalive_timeout=CONNECTION_KEEPALIVE_SECONDS,
                ttl_dns_cache=DNS_CACHE_TTL_SECONDS,
            ),
            headers={
                'Access-Token': credentials.access_token,
                'Client-Id': credentials.client_id,
                'Open-Id': credentials.open_id,
                'Accept': 'application/json',
            },
            timeout=REQUEST_TIMEOUT,
        )

    async def update_records(
        self, snapshot: models.MainSheetSnapshot, records: tuple[models.RecordWrite, ...]
    ) -> tuple[models.SmartSheetRecord, ...]:
        """Submit explicit existing rows together, without retrying ambiguous failures.

        Return successful rows for cell verification; missing rows are not successes.
        """
        ids = {record.record_id for record in records}
        if not records or None in ids or len(ids) != len(records):
            raise ValueError('批量更新必须指定非重复的现有记录 ID。')
        async with self._session_scope() as session:
            result = await self._post_operation(
                session,
                f'files/{snapshot.file_id}/sheets/{snapshot.sheet_id}',
                models.SmartSheetOperation.UPDATE_RECORDS,
                models.RecordWriteOptions(records=records),
                models.RecordsResult,
            )
        returned = [record.record_id for record in result.records]
        if (
            None in returned
            or '' in returned
            or len(set(returned)) != len(returned)
            or not set(returned) <= ids
        ):
            raise RuntimeError('批量更新响应中的记录 ID 与提交值不一致，尚不能确认成功。')
        return tuple(result.records)

    async def inspect(self, file_id: str, *, record_limit: int) -> models.InspectionReport:
        credentials = await self._store.load_credentials()
        headers = {
            'Access-Token': credentials.access_token,
            'Client-Id': credentials.client_id,
            'Open-Id': credentials.open_id,
            'Accept': 'application/json',
        }
        async with ClientSession(
            base_url=API_BASE_URL, headers=headers, timeout=REQUEST_TIMEOUT
        ) as session:
            file_id = await self._resolve_file_id(session, file_id)
            sheets = await self._get_sheets(session, file_id)
            details = await asyncio.gather(
                *(
                    self._inspect_sub_sheet(session, file_id, sheet, record_limit)
                    for sheet in sheets
                )
            )
        return models.InspectionReport(file_id=file_id, sheets=details)

    async def _all_records(
        self, session: ClientSession, endpoint: str, *, record_ids: tuple[str, ...] | None = None
    ) -> models.RecordsResult:
        """Read matching pages; an empty selection needs no record request."""
        if record_ids == ():
            return models.RecordsResult(records=[])
        records: list[models.SmartSheetRecord] = []
        offset = 0
        while True:
            page = await self._post_operation(
                session,
                endpoint,
                models.SmartSheetOperation.GET_RECORDS,
                models.RecordReadOptions(
                    offset=offset, limit=RECORD_PAGE_SIZE, record_ids=record_ids
                ),
                models.RecordsResult,
            )
            records.extend(page.records)
            if record_ids is not None and any(
                row.record_id not in record_ids for row in page.records
            ):
                raise ValueError('查询返回了未请求的记录 ID，不能安全核对。')
            if len(page.records) < RECORD_PAGE_SIZE or (
                record_ids is not None and len(records) >= len(record_ids)
            ):
                return models.RecordsResult(records=records)
            offset += len(page.records)

    @timed_async
    async def _resolve_file_id(self, session: ClientSession, value: str) -> str:
        """Convert the encoded ID embedded in a docs.qq.com URL to an API file ID."""
        if '$' in value:
            return value
        count_request()
        async with session.get(
            DRIVE_API_URL,
            params={'type': ENCODED_ID_TO_FILE_ID, 'value': value},
        ) as resp:
            payload = models.FileIdConversion.model_validate((await self._response_data(resp)).data)
        if payload.file_id:
            return payload.file_id
        raise RuntimeError('Tencent Docs returned an unexpected file-ID conversion response.')

    @timed_async
    async def _get_sheets(self, session: ClientSession, file_id: str) -> list[models.SmartSheet]:
        count_request()
        async with session.get(f'files/{file_id}/sheets') as resp:
            return models.GetSheetsData.model_validate(
                (await self._response_data(resp)).data
            ).sheets

    async def _inspect_sub_sheet(
        self,
        session: ClientSession,
        file_id: str,
        sheet: models.SmartSheet,
        record_limit: int,
    ) -> models.SubSheetInspection:
        endpoint = f'files/{file_id}/sheets/{sheet.sheet_id}'
        views, fields, records = await asyncio.gather(
            self._post_operation(
                session,
                endpoint,
                models.SmartSheetOperation.GET_VIEWS,
                models.PageOptions(offset=0, limit=VIEW_PAGE_SIZE),
                models.ViewsResult,
            ),
            self._post_operation(
                session,
                endpoint,
                models.SmartSheetOperation.GET_FIELDS,
                models.PageOptions(offset=0, limit=FIELD_PAGE_SIZE),
                models.FieldsResult,
            ),
            self._post_operation(
                session,
                endpoint,
                models.SmartSheetOperation.GET_RECORDS,
                models.PageOptions(offset=0, limit=record_limit),
                models.RecordsResult,
            ),
        )
        return models.SubSheetInspection(sheet=sheet, views=views, fields=fields, records=records)

    @timed_async
    async def _post_operation[T: BaseModel](
        self,
        session: ClientSession,
        endpoint: str,
        operation: models.SmartSheetOperation,
        options: models.SmartSheetOperationOptions,
        result_type: type[T],
    ) -> T:
        annotate(api_operation=operation.value)
        if isinstance(options, models.PageOptions):
            annotate(offset=options.offset, limit=options.limit)
        count_request()
        async with session.post(
            endpoint,
            json={operation: options.model_dump(by_alias=True, exclude_none=True)},
        ) as resp:
            result = result_type.model_validate(
                (await self._response_data(resp)).data.get(operation)
            )
        if isinstance(result, models.RecordsResult):
            annotate(rows=len(result.records))
        return result

    @staticmethod
    async def _response_data(resp: ClientResponse) -> models.TencentApiResp:
        annotate(http_status=resp.status)
        resp.raise_for_status()
        payload = models.TencentApiResp.model_validate_json(await resp.read())
        annotate(api_ret=payload.ret)
        if payload.ret != 0:
            raise RuntimeError(f'Tencent Docs API failed (ret={payload.ret}): {payload.msg}')
        return payload
