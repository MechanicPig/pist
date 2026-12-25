"""Read the version assignments in Celeste's managed assembly without executing it."""

from collections import deque
from dataclasses import dataclass
from itertools import pairwise
from typing import cast
lazy from collections.abc import Container, Iterable, Iterator
lazy from pathlib import Path
lazy from typing import Self

lazy import dnfile
lazy from dncil.cil.body.reader import read_method_body_from_bytes
lazy from dncil.cil.error import MethodBodyFormatError
lazy from dncil.cil.instruction import Instruction
lazy from dncil.clr.token import Token
lazy from dnfile.errors import dnFormatError
lazy from dnfile.mdtable import TypeDefRowStruct
lazy from dnfile.stream import MetaDataTables
lazy from pefile import DIRECTORY_ENTRY, PEFormatError

from .version import DUMMY_VERSION, Version


@dataclass(frozen=True, eq=False)
class AssemblyInfo:
    """A detected game and its optional loader. Unknown versions use DUMMY_VERSION.

    Detection results compare by identity because numeric version equality
    cannot distinguish DUMMY_VERSION from a real build such as ``0.0.0-dev``.
    """

    game_version: Version
    mod_loader_version: Version | None

    @property
    def has_mod_loader(self) -> bool:
        return self.mod_loader_version is not None

    @classmethod
    def from_game_dir(cls, game_dir: Path) -> Self | None:
        """Identify the game and Mod loader without executing their code.

        A managed Celeste.exe takes precedence over a leftover DLL. Modern Everest
        uses a native app host with the game in Celeste.dll. Return None for an
        offline content tree containing neither file.
        """
        native_host = False
        for filename in ('Celeste.exe', 'Celeste.dll'):
            path = game_dir / filename
            try:
                data = path.read_bytes()
            except FileNotFoundError:
                if native_host:
                    raise
                continue
            try:
                with dnfile.dnPE(data=data, fast_load=True, clr_lazy_load=True) as pe:
                    clr = int(DIRECTORY_ENTRY['IMAGE_DIRECTORY_ENTRY_COM_DESCRIPTOR'])
                    pe.parse_data_directories(directories=[clr])
                    if pe.net is None and filename == 'Celeste.exe':
                        # dnfile also returns None when parsing a present CLR header fails.
                        dirs = getattr(pe.OPTIONAL_HEADER, 'DATA_DIRECTORY', None)
                        if dirs and clr < len(dirs) and dirs[clr].VirtualAddress:
                            raise ValueError('Invalid CLR header')
                        native_host = True
                        continue
                    info = cls._from_assembly(pe)
            except (
                PEFormatError,
                dnFormatError,
                MethodBodyFormatError,
                IndexError,
                ValueError,
            ) as error:
                raise ValueError(f'Cannot read game versions from {path}: {error}') from error
            # Returning inside the with block makes Pyright 1.1.414 flag the final
            # return None as unreachable, even though both files can be missing.
            return info

        return None

    @classmethod
    def _from_assembly(cls, pe: dnfile.dnPE) -> Self:
        if (
            not pe.net
            or not (tables := pe.net.mdtables)
            or not tables.TypeDef
            or not tables.MethodDef
        ):
            raise ValueError('Missing CLR metadata')

        game_v = mod_loader_v = None
        for i, row in enumerate(tables.TypeDef):
            match str(row.TypeNamespace), str(row.TypeName):
                case 'Celeste', 'Celeste':
                    for code in _constructors(pe, tables, i, ('.ctor', 'orig_ctor_Celeste')):
                        if (game_v := _game_version(code, tables)) is not None:
                            break
                    else:
                        game_v = DUMMY_VERSION
                case 'Celeste.Mod', 'Everest':
                    for code in _constructors(pe, tables, i, ('.cctor',)):
                        if (mod_loader_v := _mod_loader_version(code, tables, pe.net)) is not None:
                            break
                    else:
                        mod_loader_v = DUMMY_VERSION

        if game_v is None:
            raise ValueError('Missing Celeste.Celeste type')

        return cls(game_v, mod_loader_v)


def _constructors(
    pe: dnfile.dnPE, tables: MetaDataTables, index: int, names: Container[str]
) -> Iterator[list[Instruction]]:
    """Use the TypeDef's one-based MethodDef range to avoid loading every method."""
    types, methods = tables.TypeDef, tables.MethodDef
    assert types is not None and methods is not None
    start = cast(TypeDefRowStruct, types[index].struct).MethodList_Index
    stop = (
        cast(TypeDefRowStruct, types[index + 1].struct).MethodList_Index
        if index + 1 < len(types)
        else len(methods) + 1
    )
    for rid in range(start, stop):
        method = methods.get_with_row_index(rid)
        if str(method.Name) in names and method.Rva:
            yield read_method_body_from_bytes(bytes(pe.get_data(method.Rva))).instructions


def _stores(instr: Instruction, tables: MetaDataTables, field: str) -> bool:
    token = instr.operand
    if not isinstance(token, Token):
        return False
    # MonoMod can emit MemberRef even for fields defined in the same assembly.
    for fields in (tables.Field, tables.MemberRef):
        if fields and token.table == fields.number:
            return str(fields.get_with_row_index(token.rid).Name) == field
    return False


def _game_version(code: Iterable[Instruction], tables: MetaDataTables) -> Version | None:
    # this.Version = new System.Version(major, minor[, build[, revision]])
    parts: deque[int] = deque(maxlen=4)
    for instr, store in pairwise(code):
        if isinstance(value := instr.get_ldc(), int):
            parts.append(value)
            continue
        if (
            len(parts) >= 2
            and instr.mnemonic == 'newobj'
            and store.mnemonic == 'stfld'
            and _stores(store, tables, 'Version')
        ):
            return Version(*parts)
        parts.clear()
    return None


def _mod_loader_version(
    code: Iterable[Instruction], tables: MetaDataTables, net: dnfile.ClrData
) -> Version | None:
    for load, store in pairwise(code):
        if (
            load.is_ldstr()
            and store.mnemonic == 'stsfld'
            and _stores(store, tables, 'VersionString')
        ):
            token = load.operand
            if isinstance(token, Token) and net.user_strings is not None:
                # ldstr indexes the #US heap. #Strings holds metadata names.
                value = net.user_strings.get(token.rid)
                if value is not None:
                    return Version(str(value))
    return None
