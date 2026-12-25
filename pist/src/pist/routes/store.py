"""Persist reusable map route templates."""

import sqlite3
from datetime import UTC, datetime
lazy from pathlib import Path

from pydantic import ValidationError

from pist.sqlite_store import LOCAL_DATA_PATH, SQLiteStore
from pist.timing import timed

from .models import MapRoute


class RouteStore(SQLiteStore):
    """Store the route template for each map file."""

    def __init__(self, path: Path = LOCAL_DATA_PATH) -> None:
        super().__init__(path)
        with self.connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS map_routes (
                    map_file TEXT PRIMARY KEY,
                    updated_at TEXT NOT NULL,
                    payload TEXT NOT NULL
                )
                """
            )

    @timed
    def save(self, route: MapRoute) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO map_routes (map_file, updated_at, payload)
                VALUES (?, ?, ?)
                ON CONFLICT(map_file) DO UPDATE SET
                    updated_at = excluded.updated_at,
                    payload = excluded.payload
                """,
                (route.map_file, datetime.now(tz=UTC).isoformat(), route.model_dump_json()),
            )

    def load(self, map_file: str) -> MapRoute | None:
        try:
            with self.connect() as conn:
                row = conn.execute(
                    'SELECT payload FROM map_routes WHERE map_file = ?', (map_file,)
                ).fetchone()
        except (OSError, sqlite3.Error) as error:
            raise ValueError(f'无法读取地图 {map_file!r} 的路线：{error}') from error
        if row is None:
            return None
        try:
            route = MapRoute.model_validate_json(row[0])
        except (TypeError, ValidationError, ValueError) as error:
            raise ValueError(f'地图 {map_file!r} 的已保存路线数据无效。') from error
        return route if route.map_file == map_file else None
