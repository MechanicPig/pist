"""Models and YAML parsing for the Everest Mod manifest protocol."""

lazy from typing import Annotated, Any

import yaml
from pydantic import BaseModel, Field, TypeAdapter
lazy from pydantic import PlainSerializer, PlainValidator

from berries.game.version import Version

try:
    from yaml import CBaseLoader as _BaseLoader
except ImportError:
    from yaml import BaseLoader as _BaseLoader

DEFAULT_VERSION = Version(1, 0)


def _parse_version(value: Any) -> Version:  # noqa: ANN401 - PlainValidator receives raw input.
    try:
        return Version(value)
    except TypeError as error:
        raise ValueError('must be a version string') from error


type ManifestVersion = Annotated[
    Version,
    PlainValidator(_parse_version, json_schema_input_type=str),
    PlainSerializer(lambda version: version.text, return_type=str),
]


# Pyright needs an explicit frozen=True to recognize these models as hashable.
class ModuleSpec(BaseModel, frozen=True, validate_by_name=True):
    """A module name and optional version requirement for dependency matching."""

    name: str = Field(validation_alias='Name')
    version: ManifestVersion | None = Field(default=None, validation_alias='Version')


class ModuleMeta(BaseModel, frozen=True, validate_by_name=True):
    """One complete module declaration in an Everest manifest."""

    name: str = Field(validation_alias='Name')
    version: ManifestVersion | None = Field(default=None, validation_alias='Version')
    dependencies: tuple[ModuleSpec, ...] = Field(default=(), validation_alias='Dependencies')
    optional_dependencies: tuple[ModuleSpec, ...] = Field(
        default=(), validation_alias='OptionalDependencies'
    )
    dll: str | None = Field(default=None, validation_alias='DLL')


type Manifest = tuple[ModuleMeta, ...]

_MANIFEST_ADAPTER: TypeAdapter[Manifest] = TypeAdapter(Manifest)


def parse_manifest(text: str) -> Manifest:
    """Parse Everest metadata without assuming a filename or a mod location."""
    try:
        parsed = yaml.load(text, Loader=_BaseLoader)
    except yaml.YAMLError as error:
        raise ValueError(f'Invalid Everest manifest YAML: {error}') from error
    return _MANIFEST_ADAPTER.validate_python(parsed, by_alias=True, by_name=False)
