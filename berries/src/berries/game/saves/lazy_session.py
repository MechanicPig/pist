"""An indexed Collab session with a lazily decoded, editable value."""

from .codecs.xml import tree
from .progress.session import Session


class LazySession:
    """Keep the original XML while editing or replacing the session for one SID.

    Reading value preserves a misplaced session for inspection and repair.
    Assignment and output require a matching SID. Deleting value restores lazy
    access to orig_xml.
    """

    def __init__(self, sid: str, orig_xml: str) -> None:
        if not sid:
            raise ValueError('A session SID must not be empty.')
        self._sid = sid
        self._orig_xml = orig_xml
        self._value: Session | None = None

    @property
    def sid(self) -> str:
        return self._sid

    @property
    def orig_xml(self) -> str:
        return self._orig_xml

    @property
    def has_value(self) -> bool:
        """Whether a decoded or assigned session is available without parsing XML."""
        return self._value is not None

    def validate_sid(self, session: Session) -> None:
        """Require the session to belong to this entry before using it under this key."""
        if session.sid != self.sid:
            raise ValueError(f'Session key/SID mismatch: {self.sid!r}, {session.sid!r}.')

    def _parse_session(self) -> Session:
        path = f'SessionsPerLevel[{self.sid!r}]'
        with tree.reading(path):
            root = tree.parse(self.orig_xml).getroot()
        return Session.from_xml(root, path=path)

    @property
    def value(self) -> Session:
        if self._value is None:
            self._value = self._parse_session()
        return self._value

    @value.setter
    def value(self, session: Session) -> None:
        if not isinstance(session, Session):
            raise TypeError('Expected a Session.')
        self.validate_sid(session)
        self._value = session

    @value.deleter
    def value(self) -> None:
        if self._value is None:
            raise AttributeError('value')
        self._value = None

    def tostring(self) -> str:
        """Validate untouched XML on output without keeping all sessions in memory."""
        session = self._value if self._value is not None else self._parse_session()
        self.validate_sid(session)
        return session.tostring()
