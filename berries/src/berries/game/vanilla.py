"""Read map assets and Dialog from original Game Content."""

from contextlib import nullcontext
from pathlib import Path
lazy from collections.abc import Callable, Collection, Iterator

lazy from berries.types import StrPath

from . import content, dialog
from .maps import VanillaMap

# Original-game AreaData.Load order (including interludes and Farewell), not
# the numeric chapter label. Numeric Area IDs are indices into this tuple.
VANILLA_SIDS = (
    'Celeste/0-Intro',
    'Celeste/1-ForsakenCity',
    'Celeste/2-OldSite',
    'Celeste/3-CelestialResort',
    'Celeste/4-GoldenRidge',
    'Celeste/5-MirrorTemple',
    'Celeste/6-Reflection',
    'Celeste/7-Summit',
    'Celeste/8-Epilogue',
    'Celeste/9-Core',
    'Celeste/LostLevels',
)


class VanillaContent:
    """Read original resources from the game's Content directory."""

    def __init__(self, path: StrPath) -> None:
        self._path = Path(path)

    @property
    def path(self) -> Path:
        return self._path

    def dialog_catalog(self) -> dialog.Catalog:
        """Create an independent lazy view of the original Dialog files."""
        return dialog.Catalog.from_opener(
            lambda: nullcontext(content.iter_dialog_files(self.path)), encoding='utf-8'
        )

    def iter_maps(self) -> Iterator[VanillaMap]:
        for path in content.iter_map_files(self.path):
            yield VanillaMap(path, self.path)


def load_maps(game_dir: Path) -> list[VanillaMap]:
    """Read original Game Content map paths."""
    source = VanillaContent(game_dir / content.CONTENT_DIRNAME)
    return sorted(source.iter_maps(), key=lambda item: item.file_path.as_posix().casefold())


def load_dialogs(
    game_dir: Path,
    *,
    mode: dialog.LoadMode = 'cleaned',
    languages: Collection[str] | None = None,
    on_error: Callable[[dialog.DialogReadError], None] | None = None,
) -> dict[str, dialog.Dialog]:
    """Read original Dialog defaults; on_error may handle failures and allow partial results."""
    return dialog.load_files(
        content.iter_dialog_files(
            game_dir / content.CONTENT_DIRNAME, languages=languages, on_error=on_error
        ),
        mode=mode,
        encoding='utf-8',
        on_error=on_error,
    )
