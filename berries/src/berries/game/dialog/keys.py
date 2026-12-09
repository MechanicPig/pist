"""Recognize supported language filenames and derive Dialog lookup keys."""

from berries.game.content import MAPS_DIR, ContentPath

_MAP_FILE_EXT = '.bin'

LANGUAGE_FILENAMES = {
    'pt-br': 'Brazilian Portuguese.txt',
    'en': 'English.txt',
    'fr': 'French.txt',
    'de': 'German.txt',
    'it': 'Italian.txt',
    'ja': 'Japanese.txt',
    'ko': 'Korean.txt',
    'ru': 'Russian.txt',
    'zh-cn': 'Simplified Chinese.txt',
    'es': 'Spanish.txt',
}
_LANG_BY_FILENAME = {filename.casefold(): lang for lang, filename in LANGUAGE_FILENAMES.items()}

_KEY_TRANS = str.maketrans('/-+ ', '____')


def language_from_filename(filename: str) -> str | None:
    """Identify a supported Everest Dialog language filename.

    Everest requires the ``.txt`` extension to use its canonical lowercase spelling, while
    matching the complete language filename without regard to case.
    """
    if not filename.endswith('.txt'):
        return None
    return _LANG_BY_FILENAME.get(filename.casefold())


def to_key(value: str) -> str:
    """Apply Everest's ``Extensions.DialogKeyify`` transformation."""
    return value.translate(_KEY_TRANS)


def key_from_map_file(map_file: ContentPath) -> str:
    """Convert ``Maps/<path>.bin`` into Dialog key convention."""
    path = _map_file_path(map_file)
    return to_key('_'.join(path.with_suffix('').parts[1:]))


def _map_file_path(map_file: ContentPath) -> ContentPath:
    """Validate a map file path."""
    if (
        len(map_file.parts) < 2
        or map_file.parts[0] != MAPS_DIR.name
        or map_file.suffix != _MAP_FILE_EXT
    ):
        raise ValueError(f'Not a map file path: {map_file!r}')
    return map_file


def key_from_campaign_dir(campaign_dir: ContentPath) -> str:
    """Convert a ``Maps/<campaign>`` directory into its Dialog key."""
    path = _campaign_dir_path(campaign_dir)
    return to_key('_'.join(path.parts[1:]))


def _campaign_dir_path(campaign_dir: ContentPath) -> ContentPath:
    """Validate a campaign directory path."""
    if not campaign_dir.parts or campaign_dir.parts[0] != MAPS_DIR.name:
        raise ValueError(f'Not a campaign directory: {campaign_dir!r}')
    return campaign_dir
