import json

import pytest
from pydantic import TypeAdapter, ValidationError

from berries.game.mods.manifest import (
    Manifest,
    ManifestVersion,
    ModuleMeta,
    ModuleSpec,
    parse_manifest,
)
from berries.game.version import Version


@pytest.mark.parametrize(
    ('raw', 'numbers'),
    [
        ('01.020-dev-build', (1, 20, -1, -1)),
        ('1.2.03', (1, 2, 3, -1)),
        ('1.2.3.2147483647', (1, 2, 3, 2147483647)),
    ],
)
def test_manifest_version_preserves_text_and_instances(
    raw: str, numbers: tuple[int, int, int, int]
) -> None:
    version = Version(raw)
    assert version.as_tuple() == numbers
    dependency = ModuleSpec(name='Helper', version=version)
    assert dependency.version is version
    assert dependency.model_dump()['version'] == raw
    restored = ModuleSpec.model_validate_json(dependency.model_dump_json())
    assert restored == dependency
    assert restored.version is not None and restored.version.text == raw


def test_manifest_equality_uses_numeric_versions_but_preserves_spelling() -> None:
    preview = ModuleSpec(name='Helper', version=Version('01.02-preview'))
    release = ModuleSpec(name='Helper', version=Version(1, 2))
    assert preview == release
    assert hash(preview) == hash(release)
    assert preview.model_dump()['version'] == '01.02-preview'
    assert release.model_dump()['version'] == '1.2'


def test_manifest_version_schema_and_validation_use_strings() -> None:
    adapter = TypeAdapter(ManifestVersion)
    assert adapter.json_schema(mode='validation')['type'] == 'string'
    assert adapter.json_schema(mode='serialization')['type'] == 'string'
    for value in (1.2, b'1.2', {'raw': '1.2', 'numbers': [1, 2, -1, -1]}):
        with pytest.raises(ValidationError, match='must be a version string'):
            adapter.validate_python(value)


@pytest.mark.parametrize('value', [1, '1.x'])
def test_manifest_preserves_version_value_errors(value: int | str) -> None:
    with pytest.raises(ValidationError, match='two to four'):
        ModuleSpec.model_validate({'Name': 'Helper', 'Version': value})


def test_manifest_boundary_builds_hashable_values_without_changing_json_shape() -> None:
    manifest = parse_manifest(
        """
- Name: Example
  Version: 1.2.3
  Dependencies:
    - Name: Required
      Version: 1.0
  OptionalDependencies:
    - Name: Optional
      Version: 2.0
  DLL: bin/Example.dll
  FutureField: retained-by-external-protocol
"""
    )
    metadata = manifest[0]
    assert isinstance(metadata.dependencies, tuple)
    assert isinstance(metadata.optional_dependencies, tuple)
    assert metadata.dependencies == (ModuleSpec(name='Required', version=Version('1.0')),)
    assert metadata.optional_dependencies == (ModuleSpec(name='Optional', version=Version('2.0')),)
    adapter = TypeAdapter(Manifest)
    encoded = adapter.dump_json(manifest)
    assert json.loads(encoded)[0]['dependencies'] == [{'name': 'Required', 'version': '1.0'}]
    restored = adapter.validate_json(encoded)[0]
    assert restored == metadata
    assert hash(restored) == hash(metadata)
    assert {metadata: 'owner'}[restored] == 'owner'


def test_manifest_models_reject_field_mutation_including_nested_dependencies() -> None:
    metadata = ModuleMeta(
        name='Example',
        dependencies=(ModuleSpec(name='Required'),),
        optional_dependencies=(ModuleSpec(name='Optional'),),
    )
    for target, field, value in (
        (metadata, 'name', 'Changed'),
        (metadata, 'dependencies', ()),
        (metadata.dependencies[0], 'name', 'Changed'),
        (metadata.optional_dependencies[0], 'name', 'Changed'),
    ):
        with pytest.raises(ValidationError) as error:
            setattr(target, field, value)
        assert error.value.errors()[0]['type'] == 'frozen_instance'


def test_manifest_does_not_borrow_mutable_dependency_input_lists() -> None:
    required = [{'name': 'Required'}]
    optional = [{'name': 'Optional'}]
    metadata = ModuleMeta.model_validate(
        {'name': 'Example', 'dependencies': required, 'optional_dependencies': optional}
    )
    required[0]['name'] = 'Changed'
    optional.clear()
    assert metadata.dependencies == (ModuleSpec(name='Required'),)
    assert metadata.optional_dependencies == (ModuleSpec(name='Optional'),)
    changed = ModuleMeta(name='Example', dependencies=(ModuleSpec(name='Other'),))
    assert len({metadata: 'first', changed: 'second'}) == 2
    empty = ModuleMeta(name='Example')
    assert empty.dependencies == empty.optional_dependencies == ()
    assert {empty: 'empty'}[ModuleMeta(name='Example')] == 'empty'
