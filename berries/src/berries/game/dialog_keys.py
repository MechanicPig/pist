"""Derive Dialog lookup keys from virtual paths and SIDs."""

from .content import MAPS_DIR, validate_campaign_dir_path, validate_map_file_path
lazy from .content import ContentPath

_KEY_TRANS = frozendict(str.maketrans('/-+ ', '____'))  # pyright: ignore[reportCallIssue]


def posix_key(path: str) -> str:
    """Apply Everest's ``DialogKeyify`` to a POSIX path or SID.

    Only forward slashes are treated as path separators. Backslashes are preserved.
    """
    return path.translate(_KEY_TRANS)


def map_file_key(map_file: ContentPath) -> str:
    """Convert ``Maps/<path>.bin`` into Dialog key convention."""
    validate_map_file_path(map_file)
    return posix_key('/'.join(map_file.with_suffix('').parts[1:]))


def campaign_dir_key(campaign_dir: ContentPath) -> str:
    """Convert ``Maps`` or one of its subdirectories into a Dialog key."""
    validate_campaign_dir_path(campaign_dir)
    return posix_key('/'.join(campaign_dir.parts[1:]))


def collab_campaign_key(collab_id: str) -> str:
    """Return the base Dialog key for a Collab's canonical lobby campaign."""
    return campaign_dir_key(MAPS_DIR / collab_id / '0-Lobbies')


def campaign_keys(base_key: str) -> tuple[str, ...]:
    """Return campaign name keys in lookup order, prefixed first."""
    return (f'levelset_{base_key}', base_key) if base_key else ('levelset_',)
