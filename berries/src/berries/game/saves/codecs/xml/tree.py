"""Temporary XML parsing and field access at the save boundary."""

from codecs import lookup
from contextlib import contextmanager
lazy from collections.abc import Generator

from lxml import etree

XSI = 'http://www.w3.org/2001/XMLSchema-instance'

_XML_ENCODING_NAMES = {
    'utf-8-sig': 'UTF-8',
    'utf-16-le': 'UTF-16LE',
    'utf-16-be': 'UTF-16BE',
    'utf-32-le': 'UTF-32LE',
    'utf-32-be': 'UTF-32BE',
    'iso2022_jp': 'ISO-2022-JP',
}


def is_utf8_sig(encoding: str) -> bool:
    return encoding.lower().replace('_', '-') == 'utf-8-sig'


def encoding_name(encoding: str) -> str:
    """Resolve a Python codec alias to a name accepted by the XML codec."""
    try:
        name = lookup(encoding).name
    except LookupError:
        return encoding
    return _XML_ENCODING_NAMES.get(
        name, name.replace('iso8859-', 'iso-8859-').replace('_', '-').upper()
    )


def parser(*, encoding: str | None = None) -> etree.XMLParser:
    return etree.XMLParser(
        encoding=encoding_name(encoding) if encoding is not None else None,
        resolve_entities=False,
        no_network=True,
        load_dtd=False,
        remove_blank_text=False,
        remove_comments=False,
        remove_pis=False,
        strip_cdata=False,
        ns_clean=False,
        collect_ids=False,
    )


@contextmanager
def reading(path: str) -> Generator[None]:
    """Annotate one local read. Nested decoders report their own paths."""
    try:
        yield
    except ValueError as error:
        error.add_note(f'While reading {path}.')
        raise


def child(node: etree.Element, name: str) -> etree.Element | None:
    found = None
    for item in node.iterchildren(tag=name):
        if found is not None:
            raise ValueError(f'Duplicate XML field {name!r}.')
        found = item
    return found


def text(node: etree.Element) -> str:
    return (node.text or '') + ''.join(item.tail or '' for item in node)


def is_nil(node: etree.Element) -> bool:
    return node.get(f'{{{XSI}}}nil') in ('true', '1')


def parse(data: bytes | str, *, encoding: str | None = None) -> etree.ElementTree:
    """Parse XML, optionally overriding the encoding of byte input."""
    try:
        # Unicode input is already decoded (notably Collab's embedded XML).
        # Its declaration may still say UTF-16; override it only for str input.
        encoding = 'utf-8' if isinstance(data, str) else encoding
        raw = data.encode('utf-8') if isinstance(data, str) else data
        doc = etree.fromstring(raw, parser(encoding=encoding)).getroottree()
    except (etree.XMLSyntaxError, UnicodeError) as error:
        raise ValueError(f'Invalid XML: {error}') from error
    if doc.docinfo.doctype:
        raise ValueError('Save XML must not contain a document type declaration.')
    return doc
