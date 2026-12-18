"""Small helpers shared by Berries and its consumers."""


def format_error(error: BaseException, *, message: str | None = None) -> str:
    """Append this exception's notes to its message or a caller's display text."""
    if message is None:
        message = str(error)
    if notes := getattr(error, '__notes__', None):
        return '\n'.join([message, *notes])
    return message
