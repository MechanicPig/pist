"""Regression cases for the review-only abbreviation checks."""

import ast

from check_names import name_hints


def test_parameters_fields_and_locals_have_distinct_rules() -> None:
    tree = ast.parse("""
class Db:
    resp: str

    def _dep(self, req, response):
        self.req = req
        req = None
        response = response.strip()
        language = response
        language = language.lower()
""")
    assert list(name_hints(tree)) == [
        (2, "class 'Db': spell out db (database)"),
        (3, "field 'resp': spell out resp (response)"),
        (5, "function '_dep': spell out dep (dependency)"),
        (5, "parameter 'req': spell out req (request or requirement)"),
        (6, "field 'req': spell out req (request or requirement)"),
        (9, "local 'language': prefer language -> lang"),
    ]


def test_preferred_abbreviations_apply_to_every_role() -> None:
    tree = ast.parse("""
class Temporary:
    original: str

    def initialize(self, temporary):
        original = temporary

class Temp:
    orig: str

    def _init(self, init, orig):
        self.init = init
        temp = orig
""")
    assert list(name_hints(tree)) == [
        (2, "class 'Temporary': prefer temporary -> temp"),
        (3, "field 'original': prefer original -> orig"),
        (5, "function 'initialize': prefer initialize -> init"),
        (5, "parameter 'temporary': prefer temporary -> temp"),
        (6, "local 'original': prefer original -> orig"),
    ]


def test_compound_names_can_mix_abbreviation_rules() -> None:
    tree = ast.parse("""
class OriginalResponse:
    def _init(self, url, xml, api):
        self.temp_directory = url
""")
    assert list(name_hints(tree)) == [
        (2, "class 'OriginalResponse': prefer original -> orig, consider response -> resp"),
        (4, "field 'temp_directory': consider directory -> dir"),
    ]


def test_attr_and_attrs_are_distinct() -> None:
    tree = ast.parse("""
class EntityAttributes:
    attrs: dict

    def read_attr(self, attribute, attributes):
        self.attr = attribute
        self.attrs = attributes
""")
    assert list(name_hints(tree)) == [
        (2, "class 'EntityAttributes': prefer attributes -> attrs"),
        (5, "parameter 'attribute': prefer attribute -> attr"),
        (5, "parameter 'attributes': prefer attributes -> attrs"),
    ]


def test_seps_in_single_word_parameters_and_compound_path_options() -> None:
    tree = ast.parse("""
def dumps(data, *, separators=None):
    item_separator, key_sep = separators

def scan(*, normalize_separators):
    separators = []
""")
    assert list(name_hints(tree)) == [
        (3, "local 'item_separator': prefer separator -> sep"),
        (5, "parameter 'normalize_separators': consider separators -> seps"),
        (6, "local 'separators': prefer separators -> seps"),
    ]


def test_repeated_word_has_one_suggestion_per_name() -> None:
    tree = ast.parse('def copy_directory_to_directory(): pass')
    assert list(name_hints(tree)) == [
        (1, "function 'copy_directory_to_directory': consider directory -> dir"),
    ]


def test_only_standalone_local_abbreviations_shadow_builtins() -> None:
    tree = ast.parse("""
def read():
    for directory, identifier in paths:
        pass
    directory = identifier = None
    result_directory = None
    dir = None
    id = None
    directories = []
    dirs = []
""")
    assert list(name_hints(tree)) == [
        (6, "local 'result_directory': prefer directory -> dir"),
        (7, "local 'dir': spell out dir (directory)"),
        (8, "local 'id': spell out id (identifier)"),
        (9, "local 'directories': prefer directories -> dirs"),
    ]


def test_composite_names_use_word_boundaries_and_preserve_special_methods() -> None:
    tree = ast.parse("""
class ZIPDirectory:
    def __init__(self, temporary_blacklist_path, directoryname):
        self.save_slot_number = 1
        self.originality = directoryname
""")
    assert list(name_hints(tree)) == [
        (2, "class 'ZIPDirectory': consider directory -> dir"),
        (3, "parameter 'temporary_blacklist_path': prefer temporary -> temp"),
        (4, "field 'save_slot_number': consider number -> num"),
    ]


def test_local_bindings_respect_scope_and_exclude_uses() -> None:
    tree = ast.parse("""
original = 'text'
async def read():
    global original
    original = read_text()
    return [original for original in items]

def check():
    match read():
        case str() as original:
            other.original = original
""")
    assert list(name_hints(tree)) == [
        (6, "local 'original': prefer original -> orig"),
        (10, "local 'original': prefer original -> orig"),
    ]
