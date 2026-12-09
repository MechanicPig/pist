"""Write complete replacements for user-local text configuration."""

from pathlib import Path
from tempfile import NamedTemporaryFile


def replace_local_text(path: Path, text: str) -> None:
    """Prepare UTF-8 text beside the target and replace it after closing the file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    candidate_path: Path | None = None
    try:
        with NamedTemporaryFile(
            mode='w', encoding='utf-8', dir=path.parent, prefix=f'.{path.name}-', delete=False
        ) as candidate:
            candidate_path = Path(candidate.name)
            candidate.write(text)
        candidate_path.replace(path)
    finally:
        if candidate_path is not None:
            candidate_path.unlink(missing_ok=True)
