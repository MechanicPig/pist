"""Render CLI records without mixing diagnostics into JSON output."""

import json
lazy from collections.abc import Iterable, Mapping

type Record = dict[str, object]


def _encode(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, allow_nan=False)


def show_rows(rows: Iterable[Mapping[str, object]], *, as_json: bool) -> None:
    if as_json:
        print(_encode(list(rows)))
        return
    for row in rows:
        print('  '.join(f'{key}={_encode(value)}' for key, value in row.items()))


def show_info(fields: Mapping[str, object], *, as_json: bool) -> None:
    if as_json:
        print(_encode(fields))
        return
    for key, value in fields.items():
        print(f'{key} = {_encode(value)}')
